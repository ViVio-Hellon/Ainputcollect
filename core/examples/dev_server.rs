//! 試験用: 画面を手元のブラウザー（Playwright）で動かすための入口。**配る exe には入らない**（exe はポートを開かない）。
use std::io::{BufRead, BufReader, Read, Write};
use std::net::TcpListener;

fn main() {
    ainput_core::app_config::ensure_local_dirs().unwrap();
    ainput_core::control::begin();
    ainput_core::launch::startup();
    let l = TcpListener::bind("127.0.0.1:0").unwrap();
    println!("http://{}/", l.local_addr().unwrap());
    for s in l.incoming().flatten() {
        std::thread::spawn(move || {
            let mut r = BufReader::new(s);
            let mut line = String::new();
            r.read_line(&mut line).unwrap_or(0);
            let mut size = 0;
            loop {
                let mut h = String::new();
                if r.read_line(&mut h).unwrap_or(0) == 0 || h.trim().is_empty() {
                    break;
                }
                if let Some(n) = h.to_ascii_lowercase().strip_prefix("content-length:") {
                    size = n.trim().parse().unwrap_or(0);
                }
            }
            let mut body = vec![0; size];
            if r.read_exact(&mut body).is_err() {
                return;
            }
            let mut p = line.split(' ');
            let (status, kind, out) = ainput_core::web::respond(p.next().unwrap_or(""), p.next().unwrap_or(""), &body);
            let mut s = r.into_inner();
            let _ = write!(s, "HTTP/1.1 {status} OK\r\nContent-Type: {kind}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n", out.len());
            let _ = s.write_all(&out);
        });
    }
}
