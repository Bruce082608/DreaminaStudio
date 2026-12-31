package xyz.dreaminastudio.app

import android.app.Application
import coil3.ImageLoader
import coil3.PlatformContext
import coil3.SingletonImageLoader
import xyz.dreaminastudio.core.media.DreaminaImageLoaderFactory

class DreaminaApplication : Application(), SingletonImageLoader.Factory {

    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
    }

    override fun newImageLoader(context: PlatformContext): ImageLoader {
        return DreaminaImageLoaderFactory.create(this, container.okHttpClient)
    }
}
