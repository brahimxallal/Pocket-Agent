//! Python str behaviour the parser relies on: isspace, isalnum, decimal
//! digits, strip, split and repr, with Python's own Unicode tables.

use crate::unicode::{ALNUM, DECIMAL, NOT_PRINTABLE};

fn in_ranges(table: &[(u32, u32)], c: char) -> bool {
    let cp = c as u32;
    table
        .binary_search_by(|&(lo, hi)| {
            if hi < cp {
                std::cmp::Ordering::Less
            } else if lo > cp {
                std::cmp::Ordering::Greater
            } else {
                std::cmp::Ordering::Equal
            }
        })
        .is_ok()
}

/// Python's str.isspace() (and `\s` in a str regex).
pub fn is_space(c: char) -> bool {
    c.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&c)
}

/// Python's str.isalnum() for one character.
pub fn is_alnum(c: char) -> bool {
    in_ranges(ALNUM, c)
}

/// Python's `\w` in a str regex: isalnum or underscore.
pub fn is_word(c: char) -> bool {
    c == '_' || is_alnum(c)
}

/// The value of a Python decimal digit (`\d`, str.isdecimal), any script.
pub fn decimal_value(c: char) -> Option<u32> {
    let cp = c as u32;
    let i = DECIMAL.partition_point(|&(_, hi, _)| hi < cp);
    match DECIMAL.get(i) {
        Some(&(lo, _, v)) if lo <= cp => Some(v + (cp - lo)),
        _ => None,
    }
}

/// Python's str.isprintable() for one character.
pub fn is_printable(c: char) -> bool {
    !in_ranges(NOT_PRINTABLE, c)
}

/// Python's str.strip() with no argument.
pub fn strip(s: &str) -> &str {
    s.trim_matches(is_space)
}

/// Python's str.split() with no argument.
pub fn split(s: &str) -> Vec<&str> {
    s.split(is_space).filter(|t| !t.is_empty()).collect()
}

/// Python's str.lower().
pub fn lower(s: &str) -> String {
    s.to_lowercase()
}

/// Python's repr() of a str.
pub fn repr(s: &str) -> String {
    let quote = if s.contains('\'') && !s.contains('"') { '"' } else { '\'' };
    let mut out = String::with_capacity(s.len() + 2);
    out.push(quote);
    for c in s.chars() {
        let cp = c as u32;
        match c {
            _ if c == quote || c == '\\' => {
                out.push('\\');
                out.push(c);
            }
            '\t' => out.push_str("\\t"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            _ if cp < 0x20 || cp == 0x7f => out.push_str(&format!("\\x{cp:02x}")),
            _ if cp < 0x7f => out.push(c),
            _ if is_printable(c) => out.push(c),
            _ if cp <= 0xff => out.push_str(&format!("\\x{cp:02x}")),
            _ if cp <= 0xffff => out.push_str(&format!("\\u{cp:04x}")),
            _ => out.push_str(&format!("\\U{cp:08x}")),
        }
    }
    out.push(quote);
    out
}

/// Python's len() of a str: code points.
pub fn len(s: &str) -> usize {
    s.chars().count()
}
