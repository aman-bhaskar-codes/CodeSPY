pub struct Config {
    pub name: String,
}

impl Config {
    pub fn load() -> Config {
        Config { name: default_name() } // expect: default_name=src/config.rs::default_name
    }

    pub fn describe(&self) -> String {
        format_name(&self.name) // expect: format_name=src/util.rs::format_name
    }
}

fn default_name() -> String {
    String::from("app") // expect: from=external
}

use crate::util::format_name;
