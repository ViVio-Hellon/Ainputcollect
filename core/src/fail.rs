//! うまくいかなかったときの形。断り（そのまま利用者に見せる）と、思わぬエラー（番号を付けて残す）。
use serde_json::{Map, Value};
use std::panic::Location;

#[derive(Debug, Clone)]
pub enum Fail {
    /// 業務としての断り。文言はそのまま利用者に見せる
    Refused(Box<Refused>),
    /// 思わぬエラー。`ops::perform` が番号を付ける
    Unexpected(Box<Cause>),
    /// 番号を付けて記録済み
    Recorded { event_id: String, message: String },
}

#[derive(Debug, Clone, Default)]
pub struct Refused {
    pub message: String,
    pub code: String,
    pub field: String,
    pub extra: Map<String, Value>,
}

#[derive(Debug, Clone, Default)]
pub struct Cause {
    /// 種類と文（例 `io::Error: …`）
    pub cause: String,
    /// コードのどこで（`src/collect.rs:120`）
    pub place: String,
    pub trace: String,
}

pub type Res<T> = Result<T, Fail>;

pub fn refused(message: impl Into<String>, code: &str) -> Fail {
    refused_at(message, code, "")
}

pub fn refused_at(message: impl Into<String>, code: &str, field: &str) -> Fail {
    Fail::Refused(Box::new(Refused { message: message.into(), code: code.into(), field: field.into(), extra: Map::new() }))
}

#[track_caller]
pub fn unexpected(cause: impl Into<String>) -> Fail {
    let at = Location::caller();
    let cause = cause.into();
    let place = format!("{}:{}", at.file().replace('\\', "/"), at.line());
    Fail::Unexpected(Box::new(Cause { trace: format!("{place}\n{cause}"), cause, place }))
}

impl Fail {
    pub fn message(&self) -> String {
        match self {
            Fail::Refused(r) => r.message.clone(),
            Fail::Unexpected(c) => c.cause.clone(),
            Fail::Recorded { message, .. } => message.clone(),
        }
    }
    pub fn code(&self) -> &str {
        match self {
            Fail::Refused(r) => &r.code,
            _ => "",
        }
    }
}
