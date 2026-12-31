//! 起動ファイルの文字コードと約束（.bat / .vbs / .bas は CP932 + CRLF。違うと現場で「何も起きない」になる）
use std::path::Path;

fn read(name: &str) -> (Vec<u8>, String) {
    let data = std::fs::read(Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join(name)).unwrap();
    let (text, _, bad) = encoding_rs::SHIFT_JIS.decode(&data);
    assert!(!bad, "{name} が CP932 で読めない");
    assert!(!data.starts_with(b"\xef\xbb\xbf"), "{name} に BOM がある");
    assert_eq!(text.matches('\n').count(), text.matches("\r\n").count(), "{name} の改行が CRLF でない");
    let text = text.into_owned();
    (data, text)
}

#[test]
fn 起動ファイルの約束() {
    for name in ["start.bat", "stop.bat", "launcher_check.bat", "launcher_stop.bat"] {
        let (data, text) = read(name);
        let head = text.find("chcp 932").expect("chcp が無い");
        assert!(data[..head].is_ascii(), "{name}: chcp より前は ASCII だけ");
        assert!(text.contains("%~dp0AinputCollect.exe"));
        assert_eq!(name == "start.bat", text.contains("pause"), "{name}: 待つ行は start.bat だけ");
    }
    for (name, call) in [("stop.bat", "--stop %*"), ("launcher_stop.bat", "--stop %*"), ("launcher_check.bat", "--status --text")] {
        assert!(read(name).1.ends_with(&format!("start \"\" /b /wait \"%EXE%\" {call}\r\nexit /b %errorlevel%\r\n")), "{name}");
    }
    let vbs = read("Start.vbs").1;
    assert!(!vbs.contains("WScript.Arguments"), "引数は渡さない");
    read("tools/比較用CSV出力.bas");
}
