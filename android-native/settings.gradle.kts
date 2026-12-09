pluginManagement {
    repositories {
        google {
            content {
                includeGroupByRegex("com\\.android.*")
                includeGroupByRegex("com\\.google.*")
                includeGroupByRegex("androidx.*")
            }
        }
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "DreaminaStudio"

include(":app")
include(":core:designsystem")
include(":core:media")
include(":core:model")
include(":core:network")
include(":core:updater")
include(":feature:assets")
include(":feature:auth")
include(":feature:create")
include(":feature:director")
include(":feature:inspiration")
include(":feature:profile")
include(":feature:tasks")
