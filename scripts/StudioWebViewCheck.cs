// CI-only entry point, compiled alongside the unchanged production host.
// Exercises the real EmbeddedWindow.Run, never the Edge fallback or user media.
using System;
using System.Diagnostics;
using System.IO;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class StudioWebViewCheck
{
    private static int step;
    private static bool busy;
    private static string url;

    // A new profile opens the assets area. Check the selected tab AND the
    // corresponding workspace after each click, not just a static shell.
    private const string Check = @"(() => {
        const step = __STEP__, target = step === 1 ? 'home' : 'assets';
        const tabs = [...document.querySelectorAll('.tabs[role=tablist][aria-label=工作区] button[role=tab]')];
        const area = document.querySelector('[data-workspace=' + target + ']');
        const previous = document.querySelector('[data-workspace=' + (step === 1 ? 'assets' : 'home') + ']');
        const selected = tabs[step === 1 ? 0 : 1];
        if (tabs.length !== 4 || !area || area.hidden || (step && (!previous || !previous.hidden))
            || !selected || selected.getAttribute('aria-selected') !== 'true'
            || !tabs[0].textContent.startsWith('总览') || tabs[1].textContent !== '素材') return false;
        if (step < 2) tabs[step].click();
        return true;
    })()";

    private static async void Tick(object sender, EventArgs args)
    {
        if (busy || Application.OpenForms.Count != 1) return;
        Form form = Application.OpenForms[0];
        if (form.Controls.Count != 1) return;
        WebView2 view = form.Controls[0] as WebView2;
        if (view == null || view.CoreWebView2 == null) return;
        busy = true;
        try
        {
            if (view.CoreWebView2.Source != url) return;
            string result = await view.CoreWebView2.ExecuteScriptAsync(Check.Replace("__STEP__", step.ToString()));
            if (result != "true" || view.CoreWebView2.Source != url) return;
            step++;
            if (step == 3) form.Close();
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("Embedded control probe: " + error.GetType().Name);
            step = -1;
            if (!form.IsDisposed) form.Close();
        }
        finally { busy = false; }
    }

    private static int Inspect(Process service)
    {
        var line = service.StandardOutput.ReadLineAsync();
        if (!line.Wait(30000)) throw new TimeoutException("Studio startup");
        var match = Regex.Match(line.Result ?? "", @"^Inspection UI: (http://127\.0\.0\.1:[1-9]\d{0,4}/)$");
        if (!match.Success) throw new InvalidOperationException("No Studio loopback");
        url = match.Groups[1].Value + "studio";
        string profile = Path.GetFullPath(Path.Combine(".cache", "desktop", "ci-" + Guid.NewGuid().ToString("N")));
        Directory.CreateDirectory(profile);
        using (var output = new StreamWriter(Console.OpenStandardError()) { AutoFlush = true })
        using (var timer = new Timer { Interval = 200 })
        {
            timer.Tick += Tick;
            timer.Start();
            if (!EmbeddedWindow.Run(url, profile, service, output) || step != 3 || service.HasExited)
                throw new InvalidOperationException("Embedded WebView2 did not complete both clicks");
        }
        Console.WriteLine("WEBVIEW2_OK assets > home > assets");
        return 0;
    }

    [STAThread]
    private static int Main()
    {
        if (Environment.GetEnvironmentVariable("GITHUB_ACTIONS") != "true"
            || Environment.GetEnvironmentVariable("RUNNER_OS") != "Windows") return 1;
        try
        {
            Console.WriteLine("WEBVIEW2_RUNTIME " + CoreWebView2Environment.GetAvailableBrowserVersionString());
            var start = new ProcessStartInfo(Path.GetFullPath(@".venv\Scripts\python.exe"),
                "-B -u -m gamingcreator.ui --host 127.0.0.1 --port 0")
            {
                UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true,
            };
            start.EnvironmentVariables.Remove("PYTHONPATH");
            using (var service = Process.Start(start))
            {
                try { return Inspect(service); }
                finally
                {
                    if (!service.HasExited) service.Kill();
                    if (!service.WaitForExit(5000)) throw new TimeoutException("Studio shutdown");
                }
            }
        }
        catch (Exception error)
        {
            Console.Error.WriteLine("WEBVIEW2_NOT_VERIFIED: " + error.GetType().Name + " " + error.Message);
            return 1;
        }
    }
}
