plugins { `java-library` }
java { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
dependencies {
    api("com.google.code.gson:gson:2.10")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.xerial:sqlite-jdbc:3.25.2")
}
val tlsFixture = layout.buildDirectory.file("test-tmp/gradle-tls-test.p12")
val prepareTestTls by tasks.registering(Exec::class) {
    onlyIf { !tlsFixture.get().asFile.exists() }
    doFirst { tlsFixture.get().asFile.parentFile.mkdirs() }
    commandLine(
        "${System.getProperty("java.home")}/bin/keytool", "-genkeypair", "-alias", "test-only", "-keyalg", "RSA", "-keysize", "2048",
        "-validity", "3650", "-dname", "CN=localhost", "-ext", "SAN=dns:localhost,ip:127.0.0.1", "-storetype", "PKCS12",
        "-keystore", tlsFixture.get().asFile.absolutePath, "-storepass", "test-only", "-keypass", "test-only", "-noprompt"
    )
}
tasks.test {
    dependsOn(prepareTestTls)
    systemProperty("test.keystore", tlsFixture.get().asFile.absolutePath)
    systemProperty("java.io.tmpdir", tlsFixture.get().asFile.parentFile.absolutePath)
}
