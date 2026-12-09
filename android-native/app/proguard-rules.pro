# Keep generic signatures, inner classes, and runtime annotations for Retrofit & kotlinx.serialization
-keepattributes Signature, InnerClasses, EnclosingMethod, RuntimeVisibleAnnotations, RuntimeVisibleParameterAnnotations, *Annotation*

# kotlinx.serialization: preserve @Serializable classes, Companion objects, generated $$serializer, and serializer()
-keep,includedescriptorclasses class kotlinx.serialization.** { *; }
-if @kotlinx.serialization.Serializable class **
-keepclassmembers class <1> {
    static <1>$Companion Companion;
    kotlinx.serialization.KSerializer serializer(...);
}
-if @kotlinx.serialization.Serializable class **
-keep class <1>$Companion {
    kotlinx.serialization.KSerializer serializer(...);
}
-if @kotlinx.serialization.Serializable class **
-keep class <1>$$serializer {
    *;
}

# Keep all model classes/objects/enums & serializers under xyz.dreaminastudio.core.model
-keep class xyz.dreaminastudio.core.model.** { *; }
-keepclassmembers class xyz.dreaminastudio.core.model.** { *; }

# Keep Retrofit service interfaces, @retrofit2.http.* methods, and coroutine Continuation signatures
-keep,allowobfuscation,allowshrinking interface xyz.dreaminastudio.core.network.** {
    @retrofit2.http.* <methods>;
}
-keepclassmembers,allowshrinking,allowobfuscation interface * {
    @retrofit2.http.* <methods>;
}
-keep,allowobfuscation,allowshrinking interface retrofit2.Call
-keep,allowobfuscation,allowshrinking class retrofit2.Response
-keep,allowobfuscation,allowshrinking class kotlin.coroutines.Continuation
-keepclassmembers class * {
    @retrofit2.http.* <methods>;
}
