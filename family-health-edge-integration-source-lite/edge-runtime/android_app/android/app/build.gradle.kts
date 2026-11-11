plugins {
    id("com.android.application")
    id("kotlin-android")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

android {
    buildFeatures { buildConfig = true }
    namespace = "com.familyhealth.edge.terminal"
    compileSdk = 36
    buildToolsVersion = "36.0.0"
    ndkVersion = "28.2.13676358"

    useLibrary("android.test.runner", false)
    useLibrary("android.test.base", false)
    compileOptions {
        isCoreLibraryDesugaringEnabled = true
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = JavaVersion.VERSION_17.toString()
    }

    defaultConfig {
        applicationId = "com.familyhealth.edge.terminal"
        minSdk = 26
        targetSdk = 35
        testInstrumentationRunner = "android.test.InstrumentationTestRunner"
        versionCode = flutter.versionCode
        versionName = flutter.versionName

    }

    flavorDimensions += "terminal"
    productFlavors {
        create("board") {
            dimension = "terminal"
            buildConfigField("boolean", "BOARD_LAB", "false")
            manifestPlaceholders["boardForegroundType"] = "connectedDevice"
            ndk { abiFilters += "arm64-v8a" }
        }
        create("lab") {
            dimension = "terminal"
            applicationIdSuffix = ".lab"
            versionNameSuffix = "-lab"
            buildConfigField("boolean", "BOARD_LAB", "true")
            manifestPlaceholders["boardForegroundType"] = "dataSync"
            ndk { abiFilters += "x86_64" }
        }
    }

    buildTypes {
        release {
            // CI or the vendor signing service injects the approved release key.
            // Debug signing is forbidden for product release.
            isDebuggable = false
            isMinifyEnabled = false
            isShrinkResources = false
        }
    }

    packaging {
        resources.excludes += setOf("META-INF/DEPENDENCIES", "META-INF/INDEX.LIST")
        jniLibs.excludes += listOf(
            "lib/armeabi/**",
            "lib/armeabi-v7a/**",
            "lib/x86/**",
        )
    }
}

val vendorSdk = rootProject.projectDir.resolve("../../../../../vendor-yucheng-sdk2")
check(vendorSdk.resolve("插件/libs/ycbtsdk-release-4.0.11.aar").isFile) { "Missing vendor-yucheng-sdk2 Android SDK" }
android.sourceSets.getByName("board").jniLibs.srcDirs(vendorSdk.resolve("插件/libs"))

androidComponents.beforeVariants { variant ->
    if(variant.productFlavors.any { it.second == "lab" } && variant.buildType != "debug") variant.enable = false
}
androidComponents.onVariants { variant ->
    // Flutter's FFI packaging can contribute libraries beyond the NDK ABI filter.
    val unusedAbi = if(variant.productFlavors.any { it.second == "lab" }) "arm64-v8a" else "x86_64"
    variant.packaging.jniLibs.excludes.add("lib/$unusedAbi/**")
}
dependencies {
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.4")
    implementation(project(":board-core"))
    add("boardImplementation",fileTree(vendorSdk.resolve("插件/libs")) { include("*.aar") })
    add("boardImplementation",fileTree(vendorSdk.resolve("demo/YCBleSdkDemo/app/libs")) { include("*.jar") })
    add("boardImplementation","org.greenrobot:eventbus:3.3.1")
    add("boardImplementation","com.squareup.okhttp3:okhttp:4.12.0")
    add("boardImplementation","org.eclipse.paho:org.eclipse.paho.client.mqttv3:1.1.0")
}

flutter {
    source = "../.."
}
