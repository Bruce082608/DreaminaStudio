using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

namespace DreaminaStudio.Desktop
{
    /// <summary>
    /// Installs Dreamina Studio to %LocalAppData%\DreaminaStudio\DreaminaStudio.exe
    /// and creates / manages native Windows Desktop & Start Menu (.lnk) shortcuts via
    /// Win32 IShellLinkW COM interop (zero external PowerShell or WScript dependency).
    /// </summary>
    internal static class DesktopShortcutManager
    {
        public static string CanonicalDir
        {
            get
            {
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "DreaminaStudio"
                );
            }
        }

        public static string CanonicalExePath
        {
            get { return Path.Combine(CanonicalDir, "DreaminaStudio.exe"); }
        }

        public static string CanonicalIconPath
        {
            get { return Path.Combine(CanonicalDir, "dreamina.ico"); }
        }

        public static string DesktopShortcutPath
        {
            get
            {
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
                    "Dreamina Studio.lnk"
                );
            }
        }

        public static string StartMenuShortcutPath
        {
            get
            {
                return Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.Programs),
                    "Dreamina Studio.lnk"
                );
            }
        }

        [ComImport]
        [Guid("00021401-0000-0000-C000-000000000046")]
        private class ShellLink
        {
        }

        [ComImport]
        [InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
        [Guid("000214F9-0000-0000-C000-000000000046")]
        private interface IShellLinkW
        {
            void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cchMaxPath, IntPtr pfd, int fFlags);
            void GetIDList(out IntPtr ppidl);
            void SetIDList(IntPtr pidl);
            void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszName, int cchMaxName);
            void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
            void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszDir, int cchMaxPath);
            void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
            void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszArgs, int cchMaxPath);
            void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
            void GetHotkey(out short pwHotkey);
            void SetHotkey(short wHotkey);
            void GetShowCmd(out int piShowCmd);
            void SetShowCmd(int iShowCmd);
            void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszIconPath, int cchIconPath, out int piIcon);
            void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
            void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, int dwReserved);
            void Resolve(IntPtr hwnd, int fFlags);
            void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
        }

        public static string ExtractIconToCanonical()
        {
            Directory.CreateDirectory(CanonicalDir);
            string iconPath = CanonicalIconPath;
            Assembly asm = Assembly.GetExecutingAssembly();
            string resName = null;
            foreach (string name in asm.GetManifestResourceNames())
            {
                if (name.EndsWith("dreamina.ico", StringComparison.OrdinalIgnoreCase))
                {
                    resName = name;
                    break;
                }
            }
            if (resName == null)
            {
                return File.Exists(iconPath) ? iconPath : "";
            }

            byte[] bytes;
            using (Stream s = asm.GetManifestResourceStream(resName))
            {
                if (s == null) return File.Exists(iconPath) ? iconPath : "";
                using (var ms = new MemoryStream())
                {
                    s.CopyTo(ms);
                    bytes = ms.ToArray();
                }
            }

            bool needsWrite = !File.Exists(iconPath);
            if (!needsWrite)
            {
                try
                {
                    needsWrite = new FileInfo(iconPath).Length != bytes.Length;
                }
                catch
                {
                    needsWrite = true;
                }
            }
            if (needsWrite)
            {
                File.WriteAllBytes(iconPath, bytes);
            }
            return iconPath;
        }

        public static string EnsureCanonicalExecutable()
        {
            Directory.CreateDirectory(CanonicalDir);
            string currentExe = Process.GetCurrentProcess().MainModule.FileName;
            string canonical = CanonicalExePath;

            if (string.Equals(Path.GetFullPath(currentExe), Path.GetFullPath(canonical), StringComparison.OrdinalIgnoreCase))
            {
                return canonical;
            }

            string tmp = canonical + ".tmp";
            string old = canonical + ".old";
            try
            {
                File.Copy(currentExe, tmp, true);
                if (File.Exists(old))
                {
                    try { File.Delete(old); } catch { }
                }
                if (File.Exists(canonical))
                {
                    File.Move(canonical, old);
                }
                File.Move(tmp, canonical);
                if (File.Exists(old))
                {
                    try { File.Delete(old); } catch { }
                }
                return canonical;
            }
            catch (IOException ex)
            {
                try { if (File.Exists(tmp)) File.Delete(tmp); } catch { }
                throw new InvalidOperationException("检测到另一个 Dreamina Studio 正在运行，请先关闭后再更新快捷方式。", ex);
            }
            catch (UnauthorizedAccessException ex)
            {
                try { if (File.Exists(tmp)) File.Delete(tmp); } catch { }
                throw new InvalidOperationException("无法写入桌面程序安装目录：" + ex.Message, ex);
            }
        }

        public static Dictionary<string, object> InstallToDesktop(bool includeStartMenu)
        {
            string iconPath = ExtractIconToCanonical();
            string targetExe = EnsureCanonicalExecutable();
            string iconLoc = !string.IsNullOrEmpty(iconPath) && File.Exists(iconPath) ? iconPath : targetExe;

            CreateShortcutFile(
                DesktopShortcutPath,
                targetExe,
                CanonicalDir,
                "Dreamina Studio · AI 视听创作桌面工作台",
                iconLoc
            );

            if (includeStartMenu)
            {
                string startMenuDir = Path.GetDirectoryName(StartMenuShortcutPath);
                if (!string.IsNullOrEmpty(startMenuDir))
                {
                    Directory.CreateDirectory(startMenuDir);
                }
                CreateShortcutFile(
                    StartMenuShortcutPath,
                    targetExe,
                    CanonicalDir,
                    "Dreamina Studio · AI 视听创作桌面工作台",
                    iconLoc
                );
            }

            return GetShortcutStatus();
        }

        public static Dictionary<string, object> RemoveDesktopShortcut()
        {
            try
            {
                if (File.Exists(DesktopShortcutPath))
                {
                    File.Delete(DesktopShortcutPath);
                }
            }
            catch (Exception ex)
            {
                throw new InvalidOperationException("无法移除桌面快捷方式：" + ex.Message, ex);
            }
            return GetShortcutStatus();
        }

        public static void RefreshExistingShortcuts(string targetExePath)
        {
            string exe = string.IsNullOrWhiteSpace(targetExePath) ? CanonicalExePath : targetExePath;
            string iconPath = ExtractIconToCanonical();
            string iconLoc = !string.IsNullOrEmpty(iconPath) && File.Exists(iconPath) ? iconPath : exe;
            string workDir = Path.GetDirectoryName(exe);

            try
            {
                if (File.Exists(DesktopShortcutPath))
                {
                    CreateShortcutFile(
                        DesktopShortcutPath,
                        exe,
                        workDir,
                        "Dreamina Studio · AI 视听创作桌面工作台",
                        iconLoc
                    );
                }
            }
            catch { }

            try
            {
                if (File.Exists(StartMenuShortcutPath))
                {
                    CreateShortcutFile(
                        StartMenuShortcutPath,
                        exe,
                        workDir,
                        "Dreamina Studio · AI 视听创作桌面工作台",
                        iconLoc
                    );
                }
            }
            catch { }
        }

        public static Dictionary<string, object> GetShortcutStatus()
        {
            string currentExe = "";
            try { currentExe = Process.GetCurrentProcess().MainModule.FileName; } catch { }
            string canonical = CanonicalExePath;
            string desktopDir = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);

            bool isInstalledCanonical = false;
            bool isRunningOnDesktop = false;
            try
            {
                if (!string.IsNullOrEmpty(currentExe))
                {
                    isInstalledCanonical = string.Equals(
                        Path.GetFullPath(currentExe),
                        Path.GetFullPath(canonical),
                        StringComparison.OrdinalIgnoreCase
                    );
                    string exeDir = Path.GetDirectoryName(Path.GetFullPath(currentExe)) ?? "";
                    isRunningOnDesktop = string.Equals(
                        exeDir.TrimEnd('\\', '/'),
                        Path.GetFullPath(desktopDir).TrimEnd('\\', '/'),
                        StringComparison.OrdinalIgnoreCase
                    );
                }
            }
            catch { }

            return new Dictionary<string, object>
            {
                { "desktopExists", File.Exists(DesktopShortcutPath) },
                { "startMenuExists", File.Exists(StartMenuShortcutPath) },
                { "desktopPath", DesktopShortcutPath },
                { "startMenuPath", StartMenuShortcutPath },
                { "currentExePath", currentExe },
                { "canonicalExePath", canonical },
                { "isInstalledCanonical", isInstalledCanonical },
                { "isRunningOnDesktop", isRunningOnDesktop },
            };
        }

        private static void CreateShortcutFile(
            string shortcutPath,
            string targetExePath,
            string workingDirectory,
            string description,
            string iconPath)
        {
            string dir = Path.GetDirectoryName(shortcutPath);
            if (!string.IsNullOrEmpty(dir))
            {
                Directory.CreateDirectory(dir);
            }

            IShellLinkW link = (IShellLinkW)new ShellLink();
            try
            {
                link.SetPath(targetExePath);
                if (!string.IsNullOrEmpty(workingDirectory))
                {
                    link.SetWorkingDirectory(workingDirectory);
                }
                if (!string.IsNullOrEmpty(description))
                {
                    link.SetDescription(description);
                }
                if (!string.IsNullOrEmpty(iconPath))
                {
                    link.SetIconLocation(iconPath, 0);
                }
                IPersistFile file = (IPersistFile)link;
                file.Save(shortcutPath, true);
            }
            finally
            {
                try { Marshal.FinalReleaseComObject(link); } catch { }
            }
        }
    }
}
