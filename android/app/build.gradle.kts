plugins {
    id("com.android.application")
}

// The version is the one of version.txt. `-PappVersion=1.0.1` is for the test that installs a newer one on top.
val number = providers.gradleProperty("appVersion").getOrElse(file("../version.txt").readText().trim())
val parts = Regex("""(\d+)\.(\d{1,2})\.(\d{1,2})""").matchEntire(number)!!.groupValues.drop(1).map(String::toInt)

// The site that build.py made: these files go inside the app exactly as they are.
val site = file(providers.gradleProperty("site").getOrElse("../../build/site"))
require(site.resolve("app/index.html").exists()) { "There is no site in $site. Build it first: python3 src/backend/device/build.py --out build/site" }

android {
    namespace = "financetracker.ondevice"
    compileSdk { version = release(37) }

    defaultConfig {
        // NEVER change it. The data of each person belongs to this name, to the address in Site.java and to the signing key:
        // with another one, Android installs a different app, and it is empty.
        applicationId = "financetracker.ondevice"
        minSdk = 29
        targetSdk = 37
        versionCode = parts[0] * 10000 + parts[1] * 100 + parts[2]
        versionName = number
        manifestPlaceholders["label"] = "FinanceTracker"
    }

    buildTypes {
        release {
            isMinifyEnabled = false            // what is installed is what can be read here
            vcsInfo.include = false
        }
        // The same app with another name, to try it on a phone without touching the real one or its data
        create("trial") {
            initWith(getByName("release"))
            applicationIdSuffix = ".trial"
            versionNameSuffix = "-test"
            manifestPlaceholders["label"] = "FT TEST"
        }
    }

    sourceSets["main"].assets.srcDir(site)
    androidResources { noCompress += listOf("bin", "webp", "woff2") }      // they are compressed already
    dependenciesInfo {
        includeInApk = false                   // a block that only Google can read
        includeInBundle = false
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    lint { checkReleaseBuilds = false }
}

androidComponents {
    beforeVariants(selector().withBuildType("debug")) { it.enable = false }
}

dependencies {
    // One of its annotations brings the library of Kotlin, that nothing here uses
    implementation("androidx.webkit:webkit:1.18.0") { exclude(group = "org.jetbrains.kotlin") }
}
