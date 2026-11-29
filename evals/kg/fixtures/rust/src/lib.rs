mod config;
mod util;

use crate::config::Config;

pub fn run() {
    let cfg = Config::load(); // expect: load=src/config.rs::Config.load
    println!("{}", cfg.describe()); // expect: describe=src/config.rs::Config.describe
    let n = util::tick(1); // expect: tick=src/util.rs::tick
    helper(n); // expect: helper=src/lib.rs::helper
    let mut v = Vec::new(); // expect: new=external
    v.push(n); // expect: push=external
}

fn helper(n: u32) {
    let _ = util::format_name("x"); // expect: format_name=src/util.rs::format_name
    let _ = n;
}
