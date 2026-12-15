// CAPSHOW test version: a small window around the engine bench.
// Plain C# 5 + WinForms so it builds with the compiler that ships with Windows.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;

[assembly: AssemblyTitle("CAPSHOW")]
[assembly: AssemblyProduct("CAPSHOW")]
[assembly: AssemblyCompany("Daniel Nunes")]

static class Program
{
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();

    [STAThread]
    static int Main(string[] args)
    {
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        var form = new MainForm();
        if (args.Length == 2 && args[0] == "--shot")
        {
            // Used by CI to check how the window looks.
            form.Show();
            Application.DoEvents();
            using (var bmp = new Bitmap(form.Width, form.Height))
            {
                form.DrawToBitmap(bmp, new Rectangle(Point.Empty, form.Size));
                bmp.Save(args[1], System.Drawing.Imaging.ImageFormat.Png);
            }
            return 0;
        }
        Application.Run(form);
        return 0;
    }
}

class MainForm : Form
{
    static readonly Color Back = Color.FromArgb(18, 22, 28), Panel = Color.FromArgb(29, 35, 43),
        Ink = Color.FromArgb(244, 246, 248), Soft = Color.FromArgb(170, 180, 190), Accent = Color.FromArgb(25, 196, 138);
    static readonly string[] Extensions = { ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".mp4", ".webm" };

    readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    readonly Timer timer = new Timer { Interval = 1000 };
    readonly TableLayoutPanel rows;
    readonly Button install, addPt, addEn, test, fix, recalc, report;
    readonly Label installState, audioState, testState, fixState;
    readonly NumericUpDown start, length;
    Process job;

    public MainForm()
    {
        Text = "CAPSHOW (versão de teste)";
        Font = new Font("Segoe UI", 10f);
        AutoScaleMode = AutoScaleMode.Dpi;
        AutoScaleDimensions = new SizeF(96, 96);
        BackColor = Back;
        ForeColor = Ink;
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        AutoSize = true;
        AutoSizeMode = AutoSizeMode.GrowAndShrink;
        Padding = new Padding(20);
        try { Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }

        rows = new TableLayoutPanel { AutoSize = true, ColumnCount = 1, BackColor = Back, Location = new Point(20, 20) };
        Controls.Add(rows);
        rows.Controls.Add(Text1("Teste dos motores de legendas", 16f, Ink, 4));
        rows.Controls.Add(Text1("A app de legendas ainda está em desenvolvimento. Esta versão compara os motores de "
            + "transcrição neste computador, para escolher o melhor.", 10f, Soft, 14));

        install = Btn("Instalar motores", delegate { Run("1-instalar.bat", ""); });
        installState = State();
        Step("1. Preparar (só na primeira vez)", installState, install);

        addPt = Btn("Juntar áudio em português", delegate { Add("pt"); });
        addEn = Btn("Juntar áudio em inglês", delegate { Add("en"); });
        audioState = State();
        Step("2. Escolher os áudios", audioState, addPt, addEn,
            Btn("Abrir pasta", delegate { OpenFolder("audio"); }));

        start = Num(5, 0, 600);
        length = Num(3, 1, 30);
        test = Btn("Testar", delegate { Run("2-testar.bat", "--inicio " + start.Value + " --minutos " + length.Value); });
        testState = State();
        Step("3. Testar", testState, Text2("Começar no minuto"), start, Text2("Minutos a testar"), length, test);

        fix = Btn("Abrir pasta para corrigir", delegate { OpenFolder("resultados"); });
        recalc = Btn("Recalcular", delegate { Run("3-recalcular.bat", ""); });
        report = Btn("Ver relatório", delegate { Open(Path.Combine(root, "resultados", "relatorio.html")); });
        fixState = State();
        Step("4. Ver os erros", fixState, fix, recalc, report);

        timer.Tick += delegate { RefreshState(); };
        timer.Start();
        RefreshState();
    }

    static Label Text1(string text, float size, Color color, int below)
    {
        return new Label { Text = text, AutoSize = true, MaximumSize = new Size(640, 0), ForeColor = color,
            Font = new Font("Segoe UI", size), Margin = new Padding(0, 0, 0, below) };
    }

    static Label Text2(string text)
    {
        return new Label { Text = text, AutoSize = true, ForeColor = Ink, Margin = new Padding(0, 9, 6, 0) };
    }

    static Label State()
    {
        return new Label { AutoSize = true, MaximumSize = new Size(600, 0), ForeColor = Soft, Margin = new Padding(0, 2, 0, 8) };
    }

    static NumericUpDown Num(int value, int min, int max)
    {
        return new NumericUpDown { Minimum = min, Maximum = max, Value = value, Width = 60, Margin = new Padding(0, 6, 16, 0) };
    }

    static Button Btn(string text, EventHandler click)
    {
        var b = new Button { Text = text, AutoSize = true, FlatStyle = FlatStyle.Flat, Padding = new Padding(10, 4, 10, 4),
            Margin = new Padding(0, 0, 8, 0), UseVisualStyleBackColor = false };
        b.EnabledChanged += delegate { Paint(b); };
        b.Click += click;
        Paint(b);
        return b;
    }

    static void Paint(Button b)
    {
        b.BackColor = b.Enabled ? Accent : Color.FromArgb(48, 56, 66);
        b.ForeColor = Color.FromArgb(10, 20, 16);
        b.FlatAppearance.BorderSize = 0;
    }

    void Step(string title, Label state, params Control[] controls)
    {
        var box = new TableLayoutPanel { AutoSize = true, ColumnCount = 1, BackColor = Panel, Padding = new Padding(16, 12, 16, 14),
            Margin = new Padding(0, 0, 0, 10), MinimumSize = new Size(660, 0) };
        box.Controls.Add(Text1(title, 11f, Ink, 0));
        box.Controls.Add(state);
        var line = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = new Padding(0) };
        line.Controls.AddRange(controls);
        box.Controls.Add(line);
        rows.Controls.Add(box);
    }

    int Count(string lang)
    {
        var dir = Path.Combine(root, "audio", lang);
        return Directory.Exists(dir) ? Directory.GetFiles(dir).Count(f => Extensions.Contains(Path.GetExtension(f).ToLowerInvariant())) : 0;
    }

    static void Set(Control c, string text) { if (c.Text != text) c.Text = text; }

    void RefreshState()
    {
        bool busy = job != null && !job.HasExited;
        bool ready = File.Exists(Path.Combine(root, ".venv", "pronto.txt"));
        bool data = File.Exists(Path.Combine(root, "resultados", "dados.json"));
        int pt = Count("pt"), en = Count("en");
        Set(installState, ready ? "Pronto. Os modelos são descarregados no primeiro teste."
            : "Precisa de uma placa NVIDIA, internet e cerca de 25 GB livres.");
        Set(install, ready ? "Instalar de novo" : "Instalar motores");
        Set(audioState, pt + en == 0 ? "Um podcast com vozes serve. 10 minutos chegam."
            : "Português: " + pt + "   Inglês: " + en);
        int minutes = (int)((pt + en) * length.Value * 4);
        Set(testState, busy ? "A correr na outra janela. Não a feches."
            : !ready ? "Falta preparar o passo 1."
            : pt + en == 0 ? "Falta juntar áudio."
            : "Demora cerca de " + minutes + " min, mais os downloads na primeira vez. Liga o portátil à corrente.");
        Set(fixState, data ? "Corrige os ficheiros .referencia.txt a ouvir o .excerto.wav e depois carrega em Recalcular."
            : "Fica disponível depois do teste.");
        install.Enabled = !busy;
        test.Enabled = !busy && ready && pt + en > 0;
        recalc.Enabled = !busy && data;
        fix.Enabled = data;
        report.Enabled = File.Exists(Path.Combine(root, "resultados", "relatorio.html"));
    }

    void Run(string bat, string args)
    {
        try
        {
            job = Process.Start(new ProcessStartInfo("cmd.exe", "/c \"\"" + Path.Combine(root, bat) + "\" " + args + "\"")
                { WorkingDirectory = root, UseShellExecute = false });
        }
        catch (Exception e) { Fail(e); }
        RefreshState();
    }

    void Add(string lang)
    {
        using (var d = new OpenFileDialog { Multiselect = true, Title = "Escolher áudio",
            Filter = "Áudio e vídeo|" + string.Join(";", Extensions.Select(x => "*" + x)) })
        {
            if (d.ShowDialog(this) != DialogResult.OK) return;
            try
            {
                var dir = Directory.CreateDirectory(Path.Combine(root, "audio", lang)).FullName;
                Cursor = Cursors.WaitCursor;
                foreach (var f in d.FileNames)
                {
                    var target = Path.Combine(dir, Path.GetFileName(f));
                    if (!string.Equals(Path.GetFullPath(f), target, StringComparison.OrdinalIgnoreCase)) File.Copy(f, target, true);
                }
            }
            catch (Exception e) { Fail(e); }
            finally { Cursor = Cursors.Default; }
        }
        RefreshState();
    }

    void OpenFolder(string name)
    {
        Open(Directory.CreateDirectory(Path.Combine(root, name)).FullName);
    }

    void Open(string path)
    {
        try { Process.Start(new ProcessStartInfo(path) { UseShellExecute = true }); }
        catch (Exception e) { Fail(e); }
    }

    void Fail(Exception e) { MessageBox.Show(this, e.Message, "CAPSHOW", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
}
