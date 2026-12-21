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
        versionCode = 63
        versionName = "1.0.62"
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a") }  // only real phones: keeps the on-device "Hi DTEK" listener small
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
            buildConfigField("String", "DEFAULT_SERVER", "\"${project.findProperty("releaseServerUrl") ?: "https://jarvis-calls-e6lp.onrender.com"}\"")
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

dependencies {
    // "Hi DTEK" is recognised on the phone itself (free, offline): only speech that sounds like the wake phrase is ever sent to the server
    implementation("com.alphacephei:vosk-android:0.3.47")
    implementation("net.java.dev.jna:jna:5.13.0@aar")
}

