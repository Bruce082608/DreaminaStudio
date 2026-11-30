try {
  if (localStorage.getItem('dreamina_studio_theme') === 'dark') {
    document.documentElement.dataset.theme = 'dark';
    const themeColor = document.querySelector('meta[name="theme-color"]');
    if (themeColor && themeColor.dataset.dark) {
      themeColor.content = themeColor.dataset.dark;
    }
  }
} catch {
  // The default theme is available when storage is disabled.
}
