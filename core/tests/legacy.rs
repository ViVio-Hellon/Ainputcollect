//! Store 版の Python で動かしていた端末からの引き継ぎ
use ainput_core::legacy;
use std::fs::{create_dir_all, read_to_string, remove_file, write};

#[test]
fn 無い物だけを一度だけ写し_元は残す() {
    let tmp = tempfile::tempdir().unwrap();
    let local = tmp.path().join("local");
    let store = |v: &str| tmp.path().join("Packages").join(format!("PythonSoftwareFoundation.Python.{v}_x/LocalCache/Local/AinputCollect"));
    let (old, new) = (store("3.11"), store("3.12"));
    for d in [&old, &new] {
        create_dir_all(d.join("logs/AinputCollect")).unwrap();
        create_dir_all(d.join("runtime")).unwrap();
    }
    write(old.join("settings.json"), "古い").unwrap();
    write(old.join("logs/AinputCollect/a.jsonl"), "a").unwrap();
    std::thread::sleep(std::time::Duration::from_millis(50));
    write(new.join("settings.json"), "新しい").unwrap();
    write(new.join("logs/AinputCollect/b.jsonl"), "前の版の b").unwrap();
    write(new.join("logs/ainput_1.log"), "細かい記録は写さない").unwrap();
    // 居ないプロセスのロックは片付ける
    write(new.join("runtime/app.lock"), r#"{"pid": 4000000, "started_at": 1.0, "proc_started": 1.0}"#).unwrap();
    create_dir_all(local.join("logs/AinputCollect")).unwrap();
    create_dir_all(local.join("runtime")).unwrap();
    write(local.join("logs/AinputCollect/b.jsonl"), "いまの b").unwrap();
    std::env::set_var("AINPUT_LOCAL_DIR", &local);
    std::env::set_var("AINPUT_STORE_PACKAGES", tmp.path().join("Packages"));

    assert_eq!(legacy::running(), None);
    assert!(!new.join("runtime/app.lock").exists());
    legacy::take_over();
    let text = |p: &str| read_to_string(local.join(p)).unwrap();
    assert_eq!(text("settings.json"), "新しい");
    assert_eq!(text("logs/AinputCollect/a.jsonl"), "a");
    assert_eq!(text("logs/AinputCollect/b.jsonl"), "いまの b", "ある物は上書きしない");
    assert!(!local.join("logs/ainput_1.log").exists() || !text("logs/ainput_1.log").contains("細かい"));
    assert_eq!(read_to_string(new.join("settings.json")).unwrap(), "新しい", "元は残す");
    // 「既定に戻す」で消した設定が、次の起動で生き返らない
    remove_file(local.join("settings.json")).unwrap();
    legacy::take_over();
    assert!(!local.join("settings.json").exists());
}
