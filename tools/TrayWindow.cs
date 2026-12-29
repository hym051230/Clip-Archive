// WinForms reports both the title-bar X and Form.Close() as UserClosing.
// An intentional quit, updater handoff or startup failure must always exit.
using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Runtime.Serialization;
using System.Runtime.Serialization.Json;
using System.Windows.Forms;
using System.Xml;

internal sealed class TrayWindow
{
    [DataContract]
    sealed class Settings
    {
        [DataMember(Name = "closeToTray")]
        public object CloseToTray { get; set; }
    }

    [DataContract]
    sealed class Placement
    {
        [DataMember(IsRequired = true)] public int X;
        [DataMember(IsRequired = true)] public int Y;
        [DataMember(IsRequired = true)] public int Width;
        [DataMember(IsRequired = true)] public int Height;
        [DataMember(IsRequired = true)] public bool Maximized;
    }

    readonly Form window;
    readonly NotifyIcon tray;
    readonly string preferences;
    readonly string placement;
    readonly Size minimum;
    bool exiting;
    bool restoring;
    FormWindowState previous = FormWindowState.Normal;
    Rectangle normalBounds;
    Rectangle savedBounds;
    bool savedMaximized;

    [DllImport("user32.dll")]
    static extern bool IsIconic(IntPtr handle);

    [DllImport("user32.dll")]
    static extern bool ShowWindow(IntPtr handle, int command);

    internal bool Upgrading { get; set; }

    internal TrayWindow(Form window, NotifyIcon tray, string preferences, bool safeMode = false)
    {
        this.window = window;
        this.tray = tray;
        this.preferences = preferences;
        minimum = window.MinimumSize;
        FitMinimum(Screen.PrimaryScreen.WorkingArea);
        if (!safeMode)
        {
            placement = Path.Combine(Path.GetDirectoryName(preferences), "desktop-window.json");
            LoadPlacement();
        }
        tray.DoubleClick += (s, e) => Restore();
        window.Shown += (s, e) => {
            RememberPlacement();
            Microsoft.Win32.SystemEvents.DisplaySettingsChanged += DisplayChanged;
        };
        window.Disposed += (s, e) => Microsoft.Win32.SystemEvents.DisplaySettingsChanged -= DisplayChanged;
        window.ResizeEnd += (s, e) => SavePlacement();
        window.FormClosed += (s, e) => SavePlacement();
        window.LocationChanged += (s, e) => RememberPlacement();
        window.Resize += (s, e) => {
            if (restoring || exiting) return;
            if (window.WindowState != FormWindowState.Minimized) { RememberPlacement(); return; }
            // WM_SIZE can arrive before Windows finishes minimizing. Hiding
            // inside that message can leave the HWND at (-32000, -32000).
            if (window.IsHandleCreated) window.BeginInvoke((Action)delegate {
                if (!exiting && !window.IsDisposed && window.WindowState == FormWindowState.Minimized)
                    Hide();
            });
        };
        window.FormClosing += Closing;
    }

    static bool OnScreen(Rectangle bounds)
    {
        foreach (var screen in Screen.AllScreens)
        {
            var visible = Rectangle.Intersect(bounds, screen.WorkingArea);
            // A visible bottom edge alone is useless if the title bar cannot be reached.
            if (visible.Width >= 80 && visible.Height >= 40 &&
                bounds.Top >= screen.WorkingArea.Top - 12) return true;
        }
        return false;
    }

    void RememberPlacement()
    {
        if (exiting || restoring || !window.Visible || window.WindowState == FormWindowState.Minimized ||
            IsIconic(window.Handle) || !OnScreen(window.Bounds)) return;
        previous = window.WindowState;
        if (previous == FormWindowState.Normal) normalBounds = window.Bounds;
    }

    Rectangle RecoveryBounds()
    {
        var area = Screen.FromRectangle(normalBounds).WorkingArea;
        FitMinimum(area);
        var size = new Size(Math.Min(area.Width, Math.Max(normalBounds.Width, window.MinimumSize.Width)),
                            Math.Min(area.Height, Math.Max(normalBounds.Height, window.MinimumSize.Height)));
        if (normalBounds.IsEmpty || !OnScreen(normalBounds))
            return Centered(area, normalBounds.IsEmpty ? Size.Empty : size);
        return new Rectangle(Math.Max(area.Left, Math.Min(area.Right - size.Width, normalBounds.X)),
                             Math.Max(area.Top, Math.Min(area.Bottom - size.Height, normalBounds.Y)),
                             size.Width, size.Height);
    }

    void FitMinimum(Rectangle area)
    {
        // A small monitor must still expose the entire title bar, including X.
        window.MinimumSize = new Size(Math.Min(area.Width, minimum.Width), Math.Min(area.Height, minimum.Height));
    }

    void DisplayChanged(object sender, EventArgs args)
    {
        if (!window.IsHandleCreated || window.IsDisposed) return;
        try {
            window.BeginInvoke((Action)delegate {
                if (exiting || restoring || !window.Visible || window.WindowState != FormWindowState.Normal) return;
                window.Bounds = RecoveryBounds();
            });
        }
        catch (InvalidOperationException) { } // Window closed while the monitor changed.
    }

    // Save logical state, never Windows' minimized coordinates. Keep this
    // separate from preferences.json, which is owned by the local service.
    void LoadPlacement()
    {
        Placement record;
        try
        {
            using (var stream = File.OpenRead(placement))
            {
                if (stream.Length == 0 || stream.Length > 2048) return;
                record = new DataContractJsonSerializer(typeof(Placement)).ReadObject(stream) as Placement;
            }
        }
        catch (IOException) { return; }
        catch (UnauthorizedAccessException) { return; }
        catch (SerializationException) { return; }
        catch (XmlException) { return; }
        catch (FormatException) { return; }
        catch (OverflowException) { return; }
        if (record == null || record.Width < 100 || record.Height < 80 ||
            record.Width > 65535 || record.Height > 65535 ||
            record.X < -1000000 || record.Y < -1000000 || record.X > 1000000 || record.Y > 1000000) return;
        normalBounds = new Rectangle(record.X, record.Y, record.Width, record.Height);
        window.StartPosition = FormStartPosition.Manual;
        normalBounds = RecoveryBounds();
        window.Bounds = normalBounds;
        if (record.Maximized) window.WindowState = previous = FormWindowState.Maximized;
    }

    void SavePlacement()
    {
        bool maximized = previous == FormWindowState.Maximized;
        if (placement == null || normalBounds.IsEmpty ||
            (normalBounds == savedBounds && maximized == savedMaximized)) return;
        var record = new Placement { X = normalBounds.X, Y = normalBounds.Y, Width = normalBounds.Width,
                                     Height = normalBounds.Height, Maximized = maximized };
        string temp = placement + "." + Guid.NewGuid().ToString("N") + ".tmp";
        bool created = false;
        try
        {
            using (var stream = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                created = true;
                new DataContractJsonSerializer(typeof(Placement)).WriteObject(stream, record);
            }
            if (File.Exists(placement)) File.Replace(temp, placement, null);
            else File.Move(temp, placement);
            created = false;
            savedBounds = normalBounds;
            savedMaximized = maximized;
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        finally
        {
            if (created)
            {
                try { File.Delete(temp); }
                catch (IOException) { }
                catch (UnauthorizedAccessException) { }
            }
        }
    }

    static Rectangle Centered(Rectangle area, Size size)
    {
        int width = Math.Min(area.Width, size.IsEmpty ? 1480 : size.Width);
        int height = Math.Min(area.Height, size.IsEmpty ? 960 : size.Height);
        return new Rectangle(area.X + (area.Width - width) / 2, area.Y + (area.Height - height) / 2,
                             width, height);
    }

    // Read only on a close request. Python atomically replaces this file, so
    // setting changes take effect without polling, IPC or an app restart.
    internal static bool Enabled(string path)
    {
        try
        {
            using (var file = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete))
            {
                if (file.Length == 0 || file.Length > 65536) return false;
                var reader = new DataContractJsonSerializer(typeof(Settings));
                var settings = reader.ReadObject(file) as Settings;
                return settings != null && settings.CloseToTray is bool && (bool)settings.CloseToTray;
            }
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
        catch (SerializationException) { return false; }
        catch (XmlException) { return false; }
    }

    void Closing(object sender, FormClosingEventArgs e)
    {
        if (exiting || e.CloseReason != CloseReason.UserClosing) return;
        if (Upgrading) { e.Cancel = true; return; }
        if (!Enabled(preferences)) return;
        e.Cancel = true;
        Hide();
    }

    void Hide()
    {
        SavePlacement();
        tray.Visible = true;
        window.Hide();
    }

    internal void Restore(bool resetPosition = false)
    {
        if (exiting || restoring || window.IsDisposed) return;
        restoring = true;
        try
        {
            window.Show();
            // WinForms and the native window may disagree after Hide().
            const int SW_RESTORE = 9;
            if (IsIconic(window.Handle)) ShowWindow(window.Handle, SW_RESTORE);
            if (resetPosition || window.WindowState == FormWindowState.Minimized || !OnScreen(window.Bounds)
                || (window.WindowState == FormWindowState.Normal &&
                    !Screen.FromRectangle(window.Bounds).WorkingArea.Contains(window.Bounds)))
            {
                window.WindowState = FormWindowState.Normal;
                if (resetPosition) FitMinimum(Screen.PrimaryScreen.WorkingArea);
                window.Bounds = resetPosition ? Centered(Screen.PrimaryScreen.WorkingArea, Size.Empty) : RecoveryBounds();
            }
            if (!resetPosition && previous == FormWindowState.Maximized) window.WindowState = previous;
            tray.Visible = false;
        }
        finally { restoring = false; }
        RememberPlacement();
        if (resetPosition) SavePlacement();
        window.BringToFront();
        window.Activate();
    }

    internal void Quit()
    {
        if (Upgrading || exiting || window.IsDisposed) return;
        exiting = true;
        tray.Visible = false;
        window.Close();
    }
}
