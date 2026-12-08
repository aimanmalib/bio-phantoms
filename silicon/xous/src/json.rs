//! The result file, in the schema `silicon/replay.py` writes
//! (`silicon/result.schema.json`), with an `app` object for what only the app has.

use crate::plan::Plan;
use crate::events::{self, EventReading};
use crate::run::{Outcome, Reading, Verdict};

pub const SCHEMA: &str = "bio-phantoms.board-result.v1";

/// A JSON string literal.
pub fn string(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn opt(s: Option<&str>) -> String { s.map(string).unwrap_or_else(|| "null".into()) }

fn arr<T>(xs: &[T], f: impl Fn(&T) -> String) -> String {
    format!("[{}]", xs.iter().map(f).collect::<Vec<_>>().join(", "))
}

fn word(w: &u32) -> String { string(&format!("{w:#010x}")) }

fn groups(gs: &[Vec<u32>]) -> String { arr(gs, |g| arr(g, word)) }

fn reading(r: &Reading) -> String {
    let fields = [
        ("test", string(&r.test)),
        ("clock", string(&r.clock)),
        ("target_hz", r.target_hz.to_string()),
        ("expected", groups(&r.expected)),
        ("observed", groups(&r.observed)),
        ("reads", arr(&r.observed, |g| g.len().to_string())),
        ("rx_ms", arr(&r.rx_ms, |m| m.to_string())),
        ("quantum_hz", r.quantum_hz.map(|h| h.to_string()).unwrap_or_else(|| "null".into())),
        ("core", r.core.to_string()),
        ("fifo", r.fifo.to_string()),
        ("word", opt(r.word.map(|w| format!("{w:#010x}")).as_deref())),
        ("program", arr(&r.program, word)),
        ("verdict", string(r.verdict.as_str())),
        ("elapsed_ms", r.elapsed_ms.to_string()),
    ];
    format!("{{{}}}", fields.iter().map(|(k, v)| format!("{}: {v}", string(k))).collect::<Vec<_>>().join(", "))
}

fn event_reading(r: &EventReading) -> String {
    format!(
        "{{\"test\": {}, \"clock\": {}, \"repeat\": {}, \"start\": {}, \"status\": {}, \"verdict\": {}, \"elapsed_ms\": {}}}",
        string(&r.test),
        string(&r.clock),
        r.repeat,
        word(&r.start),
        word(&r.status),
        string(r.verdict.as_str()),
        r.elapsed_ms
    )
}

fn event_list(rs: &[EventReading]) -> String {
    if rs.is_empty() {
        return "[]".into();
    }
    let items = rs.iter().map(|r| format!("      {}", event_reading(r))).collect::<Vec<_>>().join(",\n");
    format!("[\n{items}\n    ]")
}

/// Exit code of a finished run: 0 when every reading matches the RTL and every
/// event reading is one the specification permits, else 1 (the codes
/// `silicon/replay.py` uses).
pub fn exit_code(o: &Outcome) -> i32 {
    if o.readings.iter().all(|r| r.verdict == Verdict::Match) && o.events_permitted() {
        0
    } else {
        1
    }
}

pub struct Meta<'a> {
    pub started: &'a str,
    pub finished: &'a str,
    pub firmware: Option<&'a str>,
    pub host: &'a str,
    pub plan_sha256: &'a str,
}

/// The whole result document.
pub fn document(plan: &Plan, o: &Outcome, m: &Meta) -> String {
    let rtl = plan.rtl.iter().map(|(p, h)| format!("{}: {}", string(p), string(h))).collect::<Vec<_>>().join(", ");
    let app = [
        ("plan_sha256", string(m.plan_sha256)),
        ("seed", string(&format!("{:#018x}", o.seed))),
        ("seed_source", string(o.seed_source)),
        ("digest_engine", string(o.digest_engine)),
        ("transcript_sha256", string(&o.transcript_sha256)),
        ("cores", arr(&plan.cores, |c| c.to_string())),
        ("fifos", arr(&plan.fifos, |f| f.to_string())),
        ("skipped_clauses", arr(&plan.skipped, |s| string(s))),
        ("events_summary", string(&events::summary(&o.events))),
        ("events", event_list(&o.events)),
    ];
    let app = app.iter().map(|(k, v)| format!("    {}: {v}", string(k))).collect::<Vec<_>>().join(",\n");
    let results = o.readings.iter().map(|r| format!("    {}", reading(r))).collect::<Vec<_>>().join(",\n");
    let transcript = o.transcript.iter().map(|l| format!("    {}", string(l))).collect::<Vec<_>>().join(",\n");
    let top = [
        ("schema", string(SCHEMA)),
        ("started", string(m.started)),
        ("finished", string(m.finished)),
        ("status", string("finished")),
        ("exit", exit_code(o).to_string()),
        ("score", string(&o.score())),
        ("port", "null".into()),
        ("firmware", opt(m.firmware)),
        ("min_firmware", string(&plan.min_firmware)),
        ("host", string(m.host)),
        ("expected_sha256", string(&plan.expected_sha256)),
        ("rtl_sha256", format!("{{{rtl}}}")),
        ("app", format!("{{\n{app}\n  }}")),
        ("results", format!("[\n{results}\n  ]")),
        ("transcript", format!("[\n{transcript}\n  ]")),
    ];
    let body = top.iter().map(|(k, v)| format!("  {}: {v}", string(k))).collect::<Vec<_>>().join(",\n");
    format!("{{\n{body}\n}}\n")
}

/// `YYYY-MM-DDTHH:MM:SSZ` for seconds since 1970 (H. Hinnant's civil-from-days).
pub fn iso_utc(secs: u64) -> String {
    let days = (secs / 86_400) as i64;
    let rem = secs % 86_400;
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let y = yoe + era * 400 + i64::from(m <= 2);
    format!("{y:04}-{m:02}-{d:02}T{:02}:{:02}:{:02}Z", rem / 3600, rem / 60 % 60, rem % 60)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn escapes_strings() {
        assert_eq!(string("a\"b\\c\nd\u{1}"), "\"a\\\"b\\\\c\\nd\\u0001\"");
    }

    #[test]
    fn iso_dates() {
        assert_eq!(iso_utc(0), "1970-01-01T00:00:00Z");
        assert_eq!(iso_utc(951_782_400), "2000-02-29T00:00:00Z");
        assert_eq!(iso_utc(1_796_774_400 + 3_723), "2026-12-09T01:02:03Z");
    }
}
