//! The floor, read off the screen.
//!
//! A model says what it clicks: "the blue arrow". That can be wrong, and a page
//! can talk it into being wrong. So before a click the gate reads the control
//! itself, on this machine, and judges the words it finds there. The model's
//! own name still counts, but only to add a reason to ask, never to remove one.

use std::sync::OnceLock;

use pocket_types::Seen;
use regex::Regex;

use crate::floor::{has_word, RISKY_WORDS};

/// More words that ask when they stand on the control itself. They commit,
/// give access or throw something away.
pub const SCREEN_WORDS: &[&str] = &[
    "allow", "approve", "authorize", "authorise", "grant", "donate", "withdraw", "subscribe", "unsubscribe",
    "discard", "overwrite", "replace", "reset", "install", "share", "reserve", "refund", "deploy", "merge",
    "deactivate", "wipe", "shut down", "restart", "sign out", "log out", "pay now", "buy now",
    "autoriser", "accepter", "transferer", "partager", "desinstaller", "reinitialiser", "remplacer", "retirer",
    "reserver", "se deconnecter", "passer la commande", "s'abonner", "se desabonner", "redemarrer", "eteindre",
    "don't save", "dont save", "empty recycle bin", "empty trash", "i agree", "agree to", "i accept", "sign up",
    "ne pas enregistrer", "vider la corbeille", "j'accepte", "s'inscrire", "annuler la commande", "cancel order",
    // Files leaving the PC, and doors opened to others.
    "upload", "import", "attach", "choose file", "choose files", "browse files", "joindre", "televerser", "importer", "parcourir",
    "check out", "wire", "trust", "book now", "complete booking", "renew", "make public", "give access", "full control",
    "empty bin", "clear data", "clear all data", "turn off", "disable", "desactiver", "rendre public",
    "absenden", "veroffentlichen", "gonder", "wyslij", "skicka",
    "follow", "unfollow", "block", "comment", "invite", "join", "reset pc", "suivre", "bloquer", "commenter", "rejoindre", "inviter",
    // The same, in the languages a Windows PC is most often set to after English and French.
    "enviar", "eliminar", "borrar", "pagar", "comprar", "aceptar", "confirmar", "publicar", "apagar", "excluir",
    "senden", "loschen", "bezahlen", "kaufen", "bestellen", "bestatigen", "akzeptieren", "zahlungspflichtig",
    "invia", "elimina", "acquista", "conferma", "accetta", "verzenden", "verwijderen", "betalen", "kopen",
];

/// Words that mean "go on" and say nothing about with what: then the text
/// around the control decides.
const GO_ON: &[&str] = &[
    "ok", "okay", "yes", "continue", "proceed", "next", "apply", "finish", "done", "run", "start", "agree",
    "i understand", "got it", "anyway", "oui", "continuer", "poursuivre", "suivant", "appliquer", "terminer",
    "d'accord", "j'accepte", "quand meme",
];

/// What makes a dialog one that must be answered by a person.
const SERIOUS: &[&str] = &[
    "permanently", "permanent", "irreversible", "can't be undone", "cannot be undone", "can't undo", "will be lost",
    "unsaved", "payment", "charged", "total", "price", "make changes to your device", "administrator",
    "unknown publisher", "definitivement", "irreversible", "sera perdu", "seront perdus", "paiement", "montant",
    "autoriser cette application",
];

/// Words of controls that only move around or show something. A button made of
/// nothing but these goes through. Any other button gets the second look: a
/// list of risky words can't be complete, so an unknown one isn't taken for safe.
const PLAIN: &str = "a about above account accounts activity add address advanced album albums all amount an and annuler app apps \
    archive ascending assistant auto back basket below bookmark bookmarks bottom calendar calendrier cancel cart categories category center \
    chapter chats clock close collapse color colour columns contact contacts copier copy custom customize cut dark dashboard date day days \
    descending design details device devices dismiss display document documents don't done down download downloads draft drafts drawer edit editor \
    email emails examples exit expand explore export fermer fichier fichiers file files filter filters find first folder folders font for \
    format forward free from full gallery general go grid help hide history home icon image images in inbox index info \
    information insert issues item items keyboard label labels language languages last later layout learn left less library light link list \
    load location login mail manage map maps maximize media menu messages minimize mode modifier month more mouse move music my name network \
    new news next no non none not notes notifications nouveau nouvel nouvelle now of off offline on open options order orders ouvrir out \
    overview page pages parametres paste pause payments photos picture pictures play playlist playlists plus preferences previous \
    price print privacy product products profile projects properties rating read rechercher recent recents redo refresh rename renommer \
    reports results resume retour retry return review reviews right row rows save scroll search section see select selected send_later \
    sent settings shipping shop show sidebar size skip sort sound stats status stop store style subject summary support sync system tab \
    table tabs taille task tasks team text the theme time title to today tomorrow tools top track try undo up \
    user users video videos view volume week weekly what wiki window windows with word year yesterday you your zoom \
    accueil actualiser affichage afficher aide apres au aujourd'hui autre autres avant bas bibliotheque brouillon brouillons ce coller \
    colonnes contenu couper dans date de dernier derniers des detail deux documents dossier dossiers du edition effacer_filtre en \
    enregistrer enregistre fenetre filtrer filtre haut historique images imprimer inserer la langue le les liste maintenant messages \
    mise mois mon mes modifier navigateur nom nouveaux outils par photo photos plus precedent profil propos recherche reception recu \
    recus reessayer retablir semaine sous sur suivant tableau taille telecharger telechargements titre tous tout toutes trier un une \
    voir votre vos zoom boite envoyes envoye supprimes supprime corbeille spam \
    advice api articles audio battery blog bluetooth books brand brands business camera careers cards chart charts chat classic code color colours \
    columns community computers console contrast culture currency customers daily data deals debug default departments developer developers directory \
    discover display docs documentation economy electronics entertainment error errors events extensions fashion faq faqs features feed finance fitness \
    font fonts food football forum fr free friends gallery games garden glossary graphics groups guide guides health hotels ideas insights inspiration \
    insurance internet investments jobs journal kids kitchen laptops latest launcher learning legal lessons local logs machine market markets measure media \
    memories metrics mobile models monitor monthly morning movies museum nature near neighborhood newest news night notebook notebooks oldest opinion \
    options outdoor output overview papers partners people performance personalization pets phone phones places planner plans podcasts points politics \
    popular portfolio posts premium presentation pricing problems processes profiles programs quality questions radio random ranking reader reading recipes \
    records reference region regional related releases repositories research resources restaurants routes rules sample samples schedule school science \
    score scores seasons sections series services shopping sizes social solutions songs source sources specifications sports standard startup \
    statistics statement statements stations stories studio subjects support tables tags technology templates terminal terms tests themes tickets \
    timeline timetable topics traffic trailers trains transactions travel trending tutorial tutorials types university variables vehicles versions videos \
    visual warnings watch watched weather website widgets wishlist women men workspace world writing \
    commande commandes abonnements achats actualites annonces articles astuces boutique carte cartes categorie comptes conseils cours cuisine culture economie emplois \
    evenements formations horaires idees jeux livres maison marques meteo monde nouveautes pays photos politique produits promotions qui questions \
    recettes ressources sante sciences services sommes sport technologie theme trajets travail tutoriels ventes videos ville vetements voyages";

/// True when nothing on this button is unknown: plain words, numbers, or words
/// the rest of this file already judges.
pub fn harmless(text: &str) -> bool {
    static SET: OnceLock<std::collections::HashSet<&'static str>> = OnceLock::new();
    if ends_something(text) {
        return false;
    }
    let set = SET.get_or_init(|| PLAIN.split_whitespace().collect());
    split(&tidy(text)).iter().all(|w| set.contains(w.as_str()) || w.chars().any(|c| c.is_ascii_digit()) || (w.chars().count() == 1 && w.is_ascii()))
        || needs_around(text)
}

fn split(s: &str) -> Vec<String> {
    s.split(|c: char| !c.is_alphanumeric() && c != '\'').filter(|w| !w.is_empty()).map(str::to_string).collect()
}

/// Folded, with letters that were spaced out put back together: "D E L E T E".
fn tidy(text: &str) -> String {
    let folded = fold(text);
    let mut out: Vec<String> = Vec::new();
    let mut run = String::new();
    let flush = |run: &mut String, out: &mut Vec<String>| {
        // Two in a row can be anything ("Vitamin B 5 C"); three or more is a word.
        match run.chars().count() {
            0 => {}
            1 | 2 => out.extend(run.chars().map(String::from)),
            _ => out.push(run.clone()),
        }
        run.clear();
    };
    for w in folded.split_whitespace() {
        if w.chars().count() == 1 && w.chars().all(char::is_alphabetic) {
            run.push_str(w);
        } else {
            flush(&mut run, &mut out);
            out.push(w.to_string());
        }
    }
    flush(&mut run, &mut out);
    out.join(" ")
}

/// Plain words that together end something: "Close my account", "Annuler l'abonnement".
fn ends_something(text: &str) -> bool {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(concat!(
            r"\b(close|end|cancel|leave|quit|exit|stop|fermer|cloturer|annuler|quitter|resilier|arreter)\b.{0,24}",
            r"\b(accounts?|plan|subscription|membership|group|contract|service|booking|reservation|order|comptes?|abonnement|adhesion|groupe|contrat|commande)\b"
        ))
        .expect("ends")
    })
    .is_match(&tidy(text))
}

/// A program or a script by its name: opening one runs it.
fn program(text: &str) -> bool {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"(?i)\w\.(exe|msi|msix|bat|cmd|com|ps1|js|jse|vbs|vbe|wsf|hta|lnk|scr|reg|iso|img|jar|apk|dmg|pkg|sh)\b").expect("program")
    })
    .is_match(text)
}

/// Lowercase, accents folded to their plain letters, curly quotes straightened.
pub fn fold(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    for c in text.to_lowercase().chars() {
        let p = match c {
            'à' | 'á' | 'â' | 'ä' | 'ã' | 'å' => 'a',
            'ç' => 'c',
            'è' | 'é' | 'ê' | 'ë' => 'e',
            'ì' | 'í' | 'î' | 'ï' => 'i',
            'ñ' => 'n',
            'ò' | 'ó' | 'ô' | 'ö' | 'õ' => 'o',
            'ù' | 'ú' | 'û' | 'ü' => 'u',
            '’' | '‘' | '`' | '´' => '\'',
            c => c,
        };
        out.push(p);
    }
    out
}

/// Letters a reader mixes up, folded together: "De1ete", "Dele|e", "0rder".
fn blur(text: &str) -> String {
    text.chars()
        .map(|c| match c {
            '1' | '|' | 'i' | '!' => 'l',
            '0' => 'o',
            '5' => 's',
            c => c,
        })
        .collect::<String>()
        .replace("rn", "m")
}

/// Words one letter away from a risky one that mean something else: a folder of sent mail, a past event.
const NOT_IT: &[&str] = &["envoye", "envoyes", "envoyee", "supprimes", "supprimee", "deleted", "sender", "senders", "removed", "published", "payee", "payees", "confirme", "confirmed", "commande", "commandes"];

/// Off by one letter, for words long enough that this can't be another word.
fn almost(a: &str, b: &str) -> bool {
    if NOT_IT.contains(&a) {
        return false;
    }
    let (a, b): (Vec<char>, Vec<char>) = (a.chars().collect(), b.chars().collect());
    if b.len() < 6 || a.len().abs_diff(b.len()) > 1 {
        return false;
    }
    let same = a.iter().zip(&b).take_while(|(x, y)| x == y).count();
    let tail = a[same..].iter().rev().zip(b[same..].iter().rev()).take_while(|(x, y)| x == y).count();
    a.len().max(b.len()) - same - tail <= 1
}

/// The first word of `list` that `text` holds, allowing for a misread letter.
fn first_of<'a>(text: &str, list: &[&'a str]) -> Option<&'a str> {
    let plain = tidy(text);
    let blurred = blur(&plain);
    let (words, smudged) = (split(&plain), split(&blurred));
    list.iter().copied().find(|w| {
        let f = fold(w);
        let b = blur(&f);
        has_word(&plain, &f) || has_word(&blurred, &b) || words.iter().any(|t| almost(t, &f)) || smudged.iter().any(|t| almost(t, &b))
    })
}

/// Two words run together by the reader ("Paynow", "PlaceOrder").
fn run_together(text: &str) -> bool {
    const JOINED: &[&str] = &["paynow", "buynow", "placeorder", "sendnow", "deleteall", "deleteforever", "sendmessage", "confirmpurchase"];
    let t: String = fold(text).chars().filter(|c| c.is_alphanumeric()).collect();
    JOINED.iter().any(|j| t == *j)
}

/// "Send a message" in an empty message box is a hint, not a button.
pub fn is_hint(text: &str) -> bool {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"^(send|write|type|envoyer|ecrire|ecrivez|envoyez)( an?| un| your| votre)? (new |nouveau )?(message|text|reply|reponse)\b")
            .expect("hint")
    })
    .is_match(&fold(text))
}

/// "Search mail" in an empty box: what is typed there only looks something up.
pub fn is_search(text: &str) -> bool {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"^\W*(search|rechercher|chercher|recherche|find|suche|suchen|buscar|cerca|zoeken)\b(\W+\w+){0,5}\W*$").expect("search")
    })
    .is_match(&fold(text))
}

/// True when the text reader's answer can be judged by the lists above. One
/// stray letter is usually an icon taken for one, and these lists hold no
/// Chinese or Japanese: both go to the second look instead.
pub fn readable(text: &str) -> bool {
    let (mut latin, mut digits, mut other) = (0, 0, 0);
    for c in fold(text).chars() {
        match c {
            'a'..='z' => latin += 1,
            '0'..='9' => digits += 1,
            c if c.is_alphabetic() => other += 1,
            _ => {}
        }
    }
    // A ring or a bar is read as a lone 0 or 1; the other digits look like nothing else.
    let lone = latin + digits + other == 1 && text.contains(['0', '1']);
    !lone && other <= latin && (latin >= 2 || digits >= 1)
}

fn words(text: &str) -> usize {
    text.split_whitespace().count()
}

/// True when the control's own words don't say what it does, so the words
/// around it should be read too: "OK", "Yes, continue", but not "Continue shopping".
pub fn needs_around(text: &str) -> bool {
    const FILLER: &[&str] = &["i'm", "im", "sure", "now", "to", "step", "it", "please", "je", "suis", "sur", "etape", "quand", "meme"];
    let t = fold(text);
    let mut left: Vec<&str> = t.split(|c: char| !c.is_alphanumeric() && c != '\'').filter(|w| !w.is_empty()).collect();
    if left.is_empty() || left.len() > 5 || first_of(text, GO_ON).is_none() {
        return false;
    }
    let known: Vec<String> = GO_ON.iter().flat_map(|g| g.split_whitespace()).chain(FILLER.iter().copied()).map(blur).collect();
    // One stray letter is the pointer standing on the words, read as part of them.
    left.retain(|w| w.chars().count() > 1 && !known.contains(&blur(w)));
    left.is_empty()
}

/// "Format" is also the name of a menu in every editor. It is a disk being wiped only with more words.
fn plain_menu(word: &str, text: &str) -> bool {
    word == "format" && words(text) == 1
}

/// The risky word starts the sentence: "Delete my account and everything in it".
fn leads(text: &str, word: &str) -> bool {
    let t = fold(text);
    let t = t.trim_start_matches(|c: char| !c.is_alphanumeric());
    let t = ["yes, ", "yes ", "oui, ", "oui ", "please "].iter().find_map(|p| t.strip_prefix(p)).unwrap_or(t);
    t.starts_with(&fold(word))
}

/// A long run of text (a mail in a list), or a hint in a box: content, not a button.
fn content(seen: &Seen) -> bool {
    (seen.row || seen.control.is_none()) && (words(&seen.text) > 6 || is_hint(&seen.text))
}

/// True for a long line that says something risky somewhere, though not where it counts for `screen_reason`:
/// "Your order was sent" in a mail list, or a sentence that is one long link. The second look tells them apart.
pub fn mentions_risk(seen: &Seen) -> bool {
    content(seen) && !is_hint(&seen.text) && (first_of(&seen.text, RISKY_WORDS).is_some() || first_of(&seen.text, SCREEN_WORDS).is_some())
}

/// Why a click on this control needs a person, or "" when it doesn't.
/// `text` empty (nothing readable) is the caller's case: see `Gate`.
pub fn screen_reason(seen: &Seen) -> String {
    let text = seen.text.trim();
    let short: String = text.chars().take(40).collect();
    let content = content(seen);
    if program(text) {
        return format!("opens a program: \"{short}\"");
    }
    if !content && ends_something(text) {
        return format!("the screen says \"{short}\"");
    }
    let risky = first_of(text, RISKY_WORDS).or_else(|| first_of(text, SCREEN_WORDS)).filter(|w| !plain_menu(w, text));
    if let Some(w) = risky.filter(|w| !content || (!is_hint(text) && leads(text, w))) {
        return if fold(text).contains(&fold(w)) || words(text) > 1 {
            format!("the screen says \"{short}\"")
        } else {
            format!("the screen says \"{short}\" ({w})")
        };
    }
    if content && !is_hint(text) {
        // "You get this mail because you joined. Unsubscribe": the link itself was hit.
        if let Some(w) = first_of(&seen.word, RISKY_WORDS).or_else(|| first_of(&seen.word, SCREEN_WORDS)) {
            return format!("the screen says \"{w}\" there");
        }
    }
    if !content && run_together(text) {
        return format!("the screen says \"{short}\"");
    }
    if needs_around(text) {
        if let Some(w) = first_of(&seen.around, SERIOUS)
            .or_else(|| first_of(&seen.around, RISKY_WORDS))
            .or_else(|| first_of(&seen.around, SCREEN_WORDS))
        {
            return format!("\"{short}\" beside \"{w}\"");
        }
        // Yes to what? With no question to be read, a person has to say.
        if first_of(text, &["yes", "oui", "ok"]).is_some() && words(&seen.around) < 5 {
            return format!("\"{short}\" with no question that can be read");
        }
    }
    String::new()
}
