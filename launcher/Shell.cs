// CAPSHOW window: shows the interface (WebView2), prepares the engines on first run,
// starts the server and owns the fullscreen HDMI output.
// C# 5 + .NET Framework so it builds with the compiler that ships with Windows.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("CAPSHOW")]
[assembly: AssemblyProduct("CAPSHOW")]
[assembly: AssemblyCompany("Daniel Nunes")]

static class Native
{
    [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
    [DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr CreateJobObject(IntPtr a, string name);
    [DllImport("kernel32.dll")] static extern bool SetInformationJobObject(IntPtr job, int cls, ref Limits info, int size);
    [DllImport("kernel32.dll")] static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);

    [StructLayout(LayoutKind.Sequential)]
    struct Limits
    {
        public long PerProcess, PerJob; public uint Flags; public UIntPtr Min, Max; public uint Active; public UIntPtr Affinity;
        public uint Priority, Scheduling; public ulong R1, R2, R3, R4, R5, R6; public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob;
    }

    static IntPtr job;

    // Whatever happens to this window, the server and the engine never stay behind.
    public static void Tie(Process p)
    {
        if (job == IntPtr.Zero)
        {
            job = CreateJobObject(IntPtr.Zero, null);
            var l = new Limits { Flags = 0x2000 };
            SetInformationJobObject(job, 9, ref l, Marshal.SizeOf(typeof(Limits)));
        }
        AssignProcessToJobObject(job, p.Handle);
    }
}

static class Program
{
    [STAThread]
    static int Main(string[] args)
    {
        try { Native.SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch (EntryPointNotFoundException) { }
        bool first;
        using (new Mutex(true, "CAPSHOW-window", out first))
        {
            if (!first)
            {
                var other = Process.GetProcessesByName("CAPSHOW").FirstOrDefault(p => p.MainWindowHandle != IntPtr.Zero);
                if (other != null) { Native.ShowWindow(other.MainWindowHandle, 9); Native.SetForegroundWindow(other.MainWindowHandle); }
                return 0;
            }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            var form = new MainForm(args.Length == 2 && args[0] == "--selftest" ? args[1] : null);
            Application.Run(form);
            return form.ExitCode;
        }
    }
}

class MainForm : Form
{
    static readonly Color Wall = Color.FromArgb(44, 46, 48);
    readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    readonly string report;
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = Wall };
    CoreWebView2Environment env;
    Process server, setup;
    Form hdmi;
    string port;
    bool live, updating;
    public int ExitCode;

    // The interface language is kept by the app; before its first run, follow Windows.
    string L(string pt, string en)
    {
        try
        {
            var t = File.ReadAllText(Path.Combine(Data, "definicoes.json"));
            if (t.Contains("\"ui\": \"en\"")) return en;
            if (t.Contains("\"ui\": \"pt\"")) return pt;
        }
        catch (IOException) { }
        return System.Globalization.CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "pt" ? pt : en;
    }

    string Data { get { return Path.Combine(root, "dados"); } }
    string Version { get { return Assembly.GetExecutingAssembly().GetName().Version.ToString(3); } }

    public MainForm(string report)
    {
        this.report = report;
        Text = "CAPSHOW";
        BackColor = Wall;
        StartPosition = FormStartPosition.CenterScreen;
        var area = Screen.PrimaryScreen.WorkingArea;
        float k = CreateGraphics().DpiX / 96f;
        ClientSize = new Size(Math.Min((int)(1400 * k), area.Width * 95 / 100), Math.Min((int)(860 * k), area.Height * 92 / 100));
        MinimumSize = new Size(Math.Min((int)(1060 * k), area.Width), Math.Min((int)(680 * k), area.Height));
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        Controls.Add(view);
        Load += async delegate { await Begin(); };
        FormClosing += OnClosingAsk;
    }

    async Task Begin()
    {
        try
        {
            Directory.CreateDirectory(Data);
            env = await CoreWebView2Environment.CreateAsync(null, Path.Combine(root, "ferramentas", "janela"));
            await view.EnsureCoreWebView2Async(env);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            MessageBox.Show(this, L("Falta o componente WebView2 da Microsoft, que faz parte do Windows 11.\n\nInstala-o a partir de microsoft.com/edge/webview2 e abre o CAPSHOW outra vez.", "Microsoft's WebView2 component, part of Windows 11, is missing.\n\nInstall it from microsoft.com/edge/webview2 and open CAPSHOW again."), "CAPSHOW");
            Finish(2);
            return;
        }
        var core = view.CoreWebView2;
        core.Settings.AreBrowserAcceleratorKeysEnabled = false;
        core.Settings.AreDefaultContextMenusEnabled = false;
        core.Settings.IsStatusBarEnabled = false;
        core.Settings.IsZoomControlEnabled = false;
        core.SetVirtualHostNameToFolderMapping("preparar.capshow", Path.Combine(root, "app", "ui"), CoreWebView2HostResourceAccessKind.Allow);
        core.WebMessageReceived += (s, e) =>
        {
            // Only our own two pages may talk to the window.
            if (e.Source.StartsWith("https://preparar.capshow/") || (port != null && e.Source.StartsWith("http://127.0.0.1:" + port + "/")))
                OnMessage(e.TryGetWebMessageAsString());
        };
        core.NewWindowRequested += (s, e) => e.Handled = true;
        if (Ready()) await StartServer();
        else core.Navigate("https://preparar.capshow/setup.html");
    }

    bool Ready()
    {
        var mark = Path.Combine(root, ".venv", "pronto.txt");
        return File.Exists(mark) && File.ReadAllText(mark).Trim() == File.ReadAllText(Path.Combine(root, "app", "setup-id.txt")).Trim();
    }

    ProcessStartInfo Info(string file, string args)
    {
        var i = new ProcessStartInfo(file, args) { WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true };
        i.EnvironmentVariables["HF_HOME"] = Path.Combine(root, "modelos");
        i.EnvironmentVariables["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1";
        i.EnvironmentVariables["XDG_CACHE_HOME"] = i.EnvironmentVariables["DENO_DIR"] = Path.Combine(root, "ferramentas", "cache");
        i.EnvironmentVariables["PYTHONUTF8"] = "1";
        i.EnvironmentVariables["PATH"] = Path.Combine(root, ".venv", "Scripts") + ";" + Environment.GetEnvironmentVariable("PATH");
        return i;
    }

    async Task StartServer()
    {
        var file = Path.Combine(Data, "porta.txt");
        try { File.Delete(file); } catch (IOException) { }
        var info = Info(Path.Combine(root, ".venv", "Scripts", "pythonw.exe"), "app\\server.py");
        info.EnvironmentVariables["CAPSHOW_LOG"] = "1";
        info.EnvironmentVariables["CAPSHOW_VERSION"] = Version;
        // Events often have no internet: the models are already here, so never ask for them online.
        info.EnvironmentVariables["HF_HUB_OFFLINE"] = "1";
        server = Process.Start(info);
        Native.Tie(server);
        for (int i = 0; i < 240 && !server.HasExited; i++)
        {
            if (File.Exists(file))
            {
                try { port = File.ReadAllText(file).Trim(); } catch (IOException) { }
                if (!string.IsNullOrEmpty(port)) break;
            }
            await Task.Delay(250);
        }
        if (string.IsNullOrEmpty(port))
        {
            MessageBox.Show(this, L("O CAPSHOW não conseguiu arrancar. Vê o ficheiro dados\\app.log na pasta da app.", "CAPSHOW could not start. See dados\\app.log in the app folder."), "CAPSHOW");
            Finish(3);
            return;
        }
        view.CoreWebView2.Navigate("http://127.0.0.1:" + port + "/");
        Watch();
        if (report != null) await SelfTest();
    }

    async void Watch()
    {
        while (!IsDisposed)
        {
            await Task.Delay(1000);
            if (server != null && server.HasExited && !IsDisposed)
            {
                // The page keeps retrying, so it reconnects by itself when the port is the same.
                port = null;
                await StartServer();
                return;
            }
        }
    }

    void Post(string json) { if (view.CoreWebView2 != null) view.CoreWebView2.PostWebMessageAsJson(json); }

    static string Js(string s)
    {
        var b = new StringBuilder("\"");
        foreach (char c in s ?? "")
            if (c == '"' || c == '\\') b.Append('\\').Append(c);
            else if (c < 32 || c == '<') b.AppendFormat("\\u{0:x4}", (int)c);
            else b.Append(c);
        return b.Append('"').ToString();
    }

    void OnMessage(string message)
    {
        var m = message.Split('|');
        if (m[0] == "monitors") SendMonitors();
        else if (m[0] == "hdmi") { if (m[1] == "on") ShowHdmi(m[2], m[3], m[4]); else CloseHdmi(); }
        else if (m[0] == "live")
        {
            live = m[1] == "1";
            // Keep the computer and its screens awake during a show.
            Native.SetThreadExecutionState(live ? 0x80000003u : 0x80000000u);
        }
        else if (m[0] == "folder") Process.Start("explorer.exe", "\"" + Path.Combine(Data, "transcricoes") + "\"");
        else if (m[0] == "check") Post(Check());
        else if (m[0] == "open")
        {
            // Only the author's own pages: the interface never needs any other.
            if (m[1].StartsWith("https://github.com/NunesDanielPT", StringComparison.Ordinal)) Process.Start(m[1]);
        }
        else if (m[0] == "update") Update(m[1]);
        else if (m[0] == "setup") RunSetup();
    }

    // The server has already downloaded and checked the installer.
    void Update(string name)
    {
        var file = Path.Combine(root, "ferramentas", "atualizacao", Path.GetFileName(name));
        if (live || !System.Text.RegularExpressions.Regex.IsMatch(name, @"^CAPSHOW-Setup-[\d.]+\.exe$") || !File.Exists(file)) return;
        Process.Start(new ProcessStartInfo(file, "/SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /RELAUNCH=1") { UseShellExecute = true });
        updating = true;
        Close();
    }

    void SendMonitors()
    {
        var all = Screen.AllScreens.Select((s, i) => "{\"id\":" + Js(s.DeviceName) + ",\"number\":" + (i + 1) + ",\"size\":" +
            Js(s.Bounds.Width + " × " + s.Bounds.Height) + ",\"primary\":" + (s.Primary ? "true" : "false") + "}");
        Post("{\"monitors\":[" + string.Join(",", all) + "],\"hdmi\":" + (hdmi != null ? "true" : "false") + "}");
    }

    async void ShowHdmi(string device, string content, string key)
    {
        var screen = Screen.AllScreens.FirstOrDefault(s => s.DeviceName == device);
        if (screen == null || key.Length != 6 || !key.All(Uri.IsHexDigit) || !content.All(char.IsLetter)) { SendMonitors(); return; }
        var color = ColorTranslator.FromHtml("#" + key);
        var f = hdmi;
        if (f == null)
        {
            f = hdmi = new Form { FormBorderStyle = FormBorderStyle.None, StartPosition = FormStartPosition.Manual, ShowInTaskbar = false, TopMost = true, Text = "CAPSHOW HDMI" };
            f.FormClosed += delegate { hdmi = null; SendMonitors(); };
            f.Bounds = screen.Bounds;
            f.BackColor = color;
            f.Show(this);
        }
        f.Bounds = screen.Bounds;
        f.BackColor = color;
        var w = f.Controls.OfType<WebView2>().FirstOrDefault();
        if (w == null)
        {
            w = new WebView2 { Dock = DockStyle.Fill, DefaultBackgroundColor = color };
            w.KeyDown += (s, e) => { if (e.KeyCode == Keys.Escape) CloseHdmi(); };
            f.Controls.Add(w);
            await w.EnsureCoreWebView2Async(env);
            if (hdmi != f) return;
            w.CoreWebView2.Settings.AreDefaultContextMenusEnabled = false;
        }
        w.DefaultBackgroundColor = color;
        if (w.CoreWebView2 != null) w.CoreWebView2.Navigate("http://127.0.0.1:" + port + "/legendas/" + content + "?fundo=" + key);
        SendMonitors();
    }

    void CloseHdmi() { if (hdmi != null) BeginInvoke((Action)(() => { if (hdmi != null) hdmi.Close(); })); else SendMonitors(); }

    // ---------- first run ----------
    string Check()
    {
        long free = new DriveInfo(Path.GetPathRoot(root)).AvailableFreeSpace / 1000000000;
        bool cpu = Environment.GetEnvironmentVariable("CAPSHOW_CPU") != null;
        bool gpu = cpu || File.Exists(Path.Combine(Environment.SystemDirectory, "nvidia-smi.exe"));
        return "{\"free\":" + free + ",\"gpu\":" + (gpu ? "true" : "false") + "}";
    }

    void RunSetup()
    {
        if (setup != null) return;
        var info = Info("cmd.exe", "/c setup.bat");
        info.RedirectStandardOutput = info.RedirectStandardError = info.RedirectStandardInput = true;
        info.StandardOutputEncoding = info.StandardErrorEncoding = Encoding.UTF8;
        setup = new Process { StartInfo = info, EnableRaisingEvents = true };
        var log = TextWriter.Synchronized(new StreamWriter(Path.Combine(Data, "preparar.log"), false, Encoding.UTF8) { AutoFlush = true });
        DataReceivedEventHandler line = (s, e) =>
        {
            if (e.Data == null) return;
            log.WriteLine(e.Data);
            if (IsHandleCreated) BeginInvoke((Action)(() => Post("{\"line\":" + Js(e.Data) + "}")));
        };
        setup.OutputDataReceived += line;
        setup.ErrorDataReceived += line;
        setup.Exited += (s, e) => BeginInvoke((Action)(async () =>
        {
            int code = setup.ExitCode;
            setup = null;
            if (code == 0 && Ready()) await StartServer();
            else Post("{\"failed\":true}");
        }));
        setup.Start();
        Native.Tie(setup);
        setup.StandardInput.Close();
        setup.BeginOutputReadLine();
        setup.BeginErrorReadLine();
    }

    void OnClosingAsk(object sender, FormClosingEventArgs e)
    {
        if (e.CloseReason == CloseReason.UserClosing && report == null && !updating)
        {
            string q = live ? L("Estás ao vivo. Se fechares, as legendas saem do ar. Fechar mesmo?", "You are live. If you close, the captions go off air. Close anyway?")
                : setup != null ? L("A preparação ainda não acabou. Podes fechar e continuar depois. Fechar?", "The setup has not finished. You can close and continue later. Close?") : null;
            if (q != null && MessageBox.Show(this, q, "CAPSHOW", MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            {
                e.Cancel = true;
                return;
            }
        }
        foreach (var p in new[] { setup, server })
            try { if (p != null && !p.HasExited) p.Kill(); } catch { }
    }

    void Finish(int code) { ExitCode = code; BeginInvoke((Action)Close); }

    // Used by CI: is the real interface up, connected and able to open the output window?
    async Task SelfTest()
    {
        string got = "null";
        for (int i = 0; i < 60 && got == "null"; i++)
        {
            await Task.Delay(1000);
            got = await view.CoreWebView2.ExecuteScriptAsync("typeof S !== 'undefined' && S && monitors.length ? {engine: S.engine.state, state: S.state, monitors: monitors.length, version: S.version, update: S.update.state, fonts: Object.keys(lists.fonts).length, devices: lists.devices.length} : null");
        }
        ShowHdmi(Screen.PrimaryScreen.DeviceName, "original", "00B140");
        await Task.Delay(5000);
        string output = "null";
        var w = hdmi == null ? null : hdmi.Controls.OfType<WebView2>().FirstOrDefault();
        if (w != null && w.CoreWebView2 != null)
            output = await w.CoreWebView2.ExecuteScriptAsync("({page: location.pathname, colour: document.documentElement.style.background, width: innerWidth})");
        File.WriteAllText(report, "{\"ui\":" + got + ",\"hdmi\":" + output + "}");
        Finish(got == "null" || output == "null" ? 4 : 0);
    }
}
