fn main() {
    // Set by esp-idf-sys when CONFIG_HTTPD_VALIDATE_REQ is on, which src/http.rs refuses.
    println!("cargo::rustc-check-cfg=cfg(esp_idf_httpd_validate_req)");
    embuild::espidf::sysenv::output();
}
