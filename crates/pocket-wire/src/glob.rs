//! Glob patterns with Python's fnmatch.fnmatchcase meaning: `*` any run of
//! characters (newlines too), `?` one character, `[seq]` and `[!seq]` sets with
//! ranges. A `[` with no closing `]` is a plain `[`. Sets are built the way
//! fnmatch.translate builds them (Python 3.13), so odd sets such as `[z-a]`
//! (never matches) or `[!]` (any character) mean the same here.

use std::fmt;

#[derive(Clone, Debug, PartialEq, Eq)]
enum Token {
    Star,
    One,
    Char(char),
    Set { negate: bool, items: Vec<(char, char)> },
    Never,
}

/// A compiled pattern. Matching is case-sensitive and covers the whole text.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Glob {
    pattern: String,
    tokens: Vec<Token>,
}

impl fmt::Display for Glob {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.pattern)
    }
}

impl PartialEq<&str> for Glob {
    fn eq(&self, other: &&str) -> bool {
        self.pattern == *other
    }
}

/// A set Python's `re` would refuse to compile.
#[derive(Clone, Debug, PartialEq, Eq, thiserror::Error)]
#[error("bad pattern {pattern:?}: {why}")]
pub struct GlobError {
    pub pattern: String,
    pub why: String,
}

impl Glob {
    pub fn new(pattern: &str) -> Result<Glob, GlobError> {
        let tokens = translate(pattern).map_err(|why| GlobError { pattern: pattern.into(), why })?;
        Ok(Glob { pattern: pattern.into(), tokens })
    }

    pub fn as_str(&self) -> &str {
        &self.pattern
    }

    /// fnmatch.fnmatchcase(text, pattern).
    pub fn matches(&self, text: &str) -> bool {
        let text: Vec<char> = text.chars().collect();
        let toks = &self.tokens;
        let (mut t, mut p) = (0usize, 0usize);
        let mut back: Option<(usize, usize)> = None;
        loop {
            if p < toks.len() {
                match &toks[p] {
                    Token::Star => {
                        back = Some((p, t));
                        p += 1;
                        continue;
                    }
                    tok if t < text.len() && one(tok, text[t]) => {
                        p += 1;
                        t += 1;
                        continue;
                    }
                    _ => {}
                }
            } else if t == text.len() {
                return true;
            }
            match back {
                Some((bp, bt)) if bt < text.len() => {
                    back = Some((bp, bt + 1));
                    p = bp + 1;
                    t = bt + 1;
                }
                _ => return false,
            }
        }
    }
}

/// fnmatchcase for one pattern; a pattern `re` would refuse never matches.
pub fn fnmatchcase(text: &str, pattern: &str) -> bool {
    Glob::new(pattern).map(|g| g.matches(text)).unwrap_or(false)
}

fn one(tok: &Token, c: char) -> bool {
    match tok {
        Token::One => true,
        Token::Char(x) => *x == c,
        Token::Set { negate, items } => items.iter().any(|&(lo, hi)| lo <= c && c <= hi) != *negate,
        Token::Never | Token::Star => false,
    }
}

fn translate(pat: &str) -> Result<Vec<Token>, String> {
    let pat: Vec<char> = pat.chars().collect();
    let n = pat.len();
    let mut res = Vec::new();
    let mut i = 0;
    while i < n {
        let c = pat[i];
        i += 1;
        match c {
            '*' => {
                if res.last() != Some(&Token::Star) {
                    res.push(Token::Star);
                }
            }
            '?' => res.push(Token::One),
            '[' => {
                let mut j = i;
                if j < n && pat[j] == '!' {
                    j += 1;
                }
                if j < n && pat[j] == ']' {
                    j += 1;
                }
                while j < n && pat[j] != ']' {
                    j += 1;
                }
                if j >= n {
                    res.push(Token::Char('['));
                    continue;
                }
                let body = class_body(&pat, i, j)?;
                i = j + 1;
                res.push(class_token(&body)?);
            }
            _ => res.push(Token::Char(c)),
        }
    }
    Ok(res)
}

/// The regex class body fnmatch.translate writes for pat[i..j], as
/// (character, escaped) pairs. A leading unescaped '!' means negation.
fn class_body(pat: &[char], i: usize, j: usize) -> Result<Vec<(char, bool)>, String> {
    let stuff = &pat[i..j];
    let esc = |s: &[char], hyphens: bool| -> Vec<(char, bool)> {
        s.iter().map(|&c| (c, c == '\\' || (hyphens && c == '-'))).collect()
    };
    let mut body: Vec<(char, bool)> = if !stuff.contains(&'-') {
        esc(stuff, false)
    } else {
        let mut chunks: Vec<Vec<char>> = Vec::new();
        let mut i = i;
        let mut k = if pat[i] == '!' { i + 2 } else { i + 1 };
        loop {
            let found = (k..j).find(|&x| pat[x] == '-');
            let Some(kk) = found else { break };
            chunks.push(pat[i..kk].to_vec());
            i = kk + 1;
            k = kk + 3;
        }
        let chunk = pat[i.min(j)..j].to_vec();
        if !chunk.is_empty() {
            chunks.push(chunk);
        } else if let Some(last) = chunks.last_mut() {
            last.push('-');
        }
        // Remove empty ranges: invalid in a regex.
        let mut k = chunks.len().saturating_sub(1);
        while k > 0 {
            // Python raises IndexError here on an emptied chunk.
            let (Some(a), Some(b)) = (chunks[k - 1].last().copied(), chunks[k].first().copied()) else {
                return Err("set fnmatch can't translate".into());
            };
            if a > b {
                let mut merged = chunks[k - 1][..chunks[k - 1].len() - 1].to_vec();
                merged.extend_from_slice(&chunks[k][1..]);
                chunks[k - 1] = merged;
                chunks.remove(k);
            }
            k -= 1;
        }
        let mut out = Vec::new();
        for (x, s) in chunks.iter().enumerate() {
            if x > 0 {
                out.push(('-', false));
            }
            out.extend(esc(s, true));
        }
        out
    };
    // Escape set operations (&&, ~~ and ||).
    for item in body.iter_mut() {
        if matches!(item.0, '&' | '~' | '|') {
            item.1 = true;
        }
    }
    if let Some(first) = body.first_mut() {
        if !first.1 && (first.0 == '^' || first.0 == '[') {
            first.1 = true;
        }
    }
    Ok(body)
}

/// Read a class body the way Python's sre_parse reads `[...]`.
fn class_token(body: &[(char, bool)]) -> Result<Token, String> {
    if body.is_empty() {
        return Ok(Token::Never);
    }
    if body == [('!', false)] {
        return Ok(Token::One);
    }
    let (negate, body) = match body.first() {
        Some(('!', false)) => (true, &body[1..]),
        _ => (false, body),
    };
    let mut items = Vec::new();
    let mut p = 0;
    while p < body.len() {
        let (c1, _) = body[p];
        p += 1;
        if p < body.len() && body[p] == ('-', false) {
            p += 1;
            let Some(&(c2, _)) = body.get(p) else {
                // "a-" before the closing bracket: a and a plain hyphen.
                items.push((c1, c1));
                items.push(('-', '-'));
                break;
            };
            p += 1;
            if c2 < c1 {
                return Err("bad character range".into());
            }
            items.push((c1, c2));
        } else {
            items.push((c1, c1));
        }
    }
    Ok(Token::Set { negate, items })
}
