pub fn format_name(name: &str) -> String {
    name.trim().to_string() // expect: trim=external; to_string=external
}

pub fn tick(count: u32) -> u32 {
    count + 1
}
