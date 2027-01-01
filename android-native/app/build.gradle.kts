import java.io.File
import java.util.Properties
import org.gradle.api.GradleException

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
    alias(libs.plugins.kotlin.serialization)
}

val appVersionCode = (project.findProperty("APP_VERSION_CODE")?.toString()?.toIntOrNull()) ?: 1
val appVersionName = (project.findProperty("APP_VERSION_NAME")?.toString()) ?: "1.0.0"

val keystorePropertiesFile = rootProject.file("keystore.properties")
val keystoreProperties = Properties()
var resolvedReleaseStoreFile: File? = null
if (keystorePropertiesFile.exists()) {
    keystorePropertiesFile.inputStream().use { stream ->
        keystoreProperties.load(stream)
    }
    val configuredStore = keystoreProperties.getProperty("storeFile")?.trim()
    if (configuredStore.isNullOrEmpty()) {
        throw GradleException("keystore.properties exists but is missing a non-blank 'storeFile' property.")
    }
    val candidateStoreFile = rootProject.file(configuredStore)
    if (!candidateStoreFile.exists()) {
        throw GradleException(
            "Release keystore file does not exist at '${candidateStoreFile.absolutePath}' " +
                "(configured via storeFile='$configuredStore' in keystore.properties)."
        )
    }
    resolvedReleaseStoreFile = candidateStoreFile
}
val hasReleaseKeystore = resolvedReleaseStoreFile != null

android {
    namespace = "xyz.dreaminastudio.app"
    compileSdk = 37

    defaultConfig {
        applicationId = "xyz.dreaminastudio.app"
        minSdk = 26
        targetSdk = 37
        versionCode = appVersionCode
        versionName = appVersionName
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_21
        targetCompatibility = JavaVersion.VERSION_21
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    signingConfigs {
        if (hasReleaseKeystore) {
            create("release") {
                storeFile = resolvedReleaseStoreFile
                storePassword = keystoreProperties.getProperty("storePassword")
                keyAlias = keystoreProperties.getProperty("keyAlias")
                keyPassword = keystoreProperties.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            if (hasReleaseKeystore) {
                signingConfig = signingConfigs.getByName("release")
            }
            isMinifyEnabled = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro",
            )
        }
    }
}

dependencies {
    implementation(project(":core:designsystem"))
    implementation(project(":core:model"))
    implementation(project(":core:network"))
    implementation(project(":core:media"))
    implementation(project(":core:updater"))
    implementation(project(":feature:assets"))
    implementation(project(":feature:auth"))
    implementation(project(":feature:create"))
    implementation(project(":feature:director"))
    implementation(project(":feature:inspiration"))
    implementation(project(":feature:profile"))
    implementation(project(":feature:tasks"))

    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.core.splashscreen)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(libs.androidx.lifecycle.viewmodel.compose)
    implementation(libs.androidx.lifecycle.viewmodel.ktx)
    implementation(libs.androidx.navigation.compose)
    implementation(libs.androidx.browser)
    implementation(libs.coil.compose)
    implementation(libs.kotlinx.coroutines.android)
    implementation(libs.kotlinx.serialization.json)
    implementation(libs.okhttp)
    implementation(libs.okhttp.logging)
    implementation(libs.retrofit)
    implementation(libs.retrofit.converter.kotlinx.serialization)

    testImplementation(libs.junit)

    androidTestImplementation(libs.androidx.test.runner)
    androidTestImplementation(libs.androidx.test.ext.junit)
    androidTestImplementation(libs.androidx.test.uiautomator)
    androidTestImplementation(libs.okhttp.mockwebserver)
}
