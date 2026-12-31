//! アイカス実績照会の中身。窓（`src-tauri`）はここの `api::call` だけを呼ぶ。
//!
//! ```text
//! 画面（web/）──app://localhost/──▶ api ──▶ ops（記録しながら行う）──▶ actions（操作1つぶん）
//!                                              └─ event_log / logging       └─ collect・cancels・terminals・lot_history・master・places・printing
//! 起動・停止・通知: launch / instance / control（連携契約 v1）/ legacy（前の版 = Python 版の後始末）
//! ```
pub mod actions;
pub mod api;
pub mod app_config;
pub mod cancels;
pub mod collect;
pub mod columns;
pub mod compare;
pub mod config;
pub mod control;
pub mod csv_store;
pub mod detail;
pub mod event_log;
pub mod event_rules;
pub mod fail;
pub mod formats;
pub mod headers;
pub mod instance;
pub mod jobs;
pub mod launch;
pub mod legacy;
pub mod logging;
pub mod lot_history;
pub mod master;
pub mod ops;
pub mod places;
pub mod printing;
pub mod process;
pub mod py;
pub mod shell_open;
pub mod source_files;
pub mod state;
pub mod terminals;
pub mod web;
pub mod xlsx;
