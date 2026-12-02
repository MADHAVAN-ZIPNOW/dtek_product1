import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Release signing (a key that stays the same, so people can update the app later). Created once; see keystore.properties (never committed).
val keystoreProps = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "com.zipnow.jarvis"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.dtek.app"
        minSdk = 26
        targetSdk = 35
        versionCode = 24
        versionName = "1.0.23"
        buildConfigField("String", "DEFAULT_SERVER", "\"${project.findProperty("jarvisServerUrl") ?: "http://10.0.2.2:8002"}\"")
    }

    signingConfigs {
        if (keystoreProps.containsKey("storeFile")) {
            create("release") {
                storeFile = rootProject.file(keystoreProps["storeFile"] as String)
                storePassword = keystoreProps["storePassword"] as String
                keyAlias = keystoreProps["keyAlias"] as String
                keyPassword = keystoreProps["keyPassword"] as String
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // A release build ALWAYS points at the public server (never at a PC on the local network), unless -PreleaseServerUrl=... says otherwise.
            buildConfigField("String", "DEFAULT_SERVER", "\"${project.findProperty("releaseServerUrl") ?: "https://jarvis-calls.onrender.com"}\"")
            if (keystoreProps.containsKey("storeFile")) signingConfig = signingConfigs.getByName("release")
        }
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }
}
