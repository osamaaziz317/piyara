using System;
using System.Diagnostics;
using System.IO;
using System.ServiceProcess;
using System.Threading;

// The worker owns the LAN sockets. A pipe lets it finish in-flight writes and
// backups on STOP, and detect EOF if Windows terminates the service host.
internal sealed class LanService : ServiceBase
{
    private readonly ManualResetEvent startup = new ManualResetEvent(false);
    private Process worker;
    private volatile bool stopping;
    private volatile bool ready;

    private LanService()
    {
        ServiceName = "FMSolutionsLAN";
        CanShutdown = true;
        AutoLog = false;
    }

    protected override void OnStart(string[] args)
    {
        string directory = AppDomain.CurrentDomain.BaseDirectory;
        string executable = Path.Combine(directory, "FM Solutions LAN.exe");
        var start = new ProcessStartInfo(executable, "--lan-server")
        {
            WorkingDirectory = directory,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true
        };
        worker = new Process { StartInfo = start };
        worker.OutputDataReceived += (sender, line) =>
        {
            if (line.Data == "READY")
            {
                ready = true;
                startup.Set();
            }
        };
        worker.Exited += (sender, e) =>
        {
            startup.Set();
            if (!stopping && ready)
            {
                // Let the Service Control Manager restart an unexpected exit.
                Environment.Exit(1);
            }
        };
        worker.Start();
        try
        {
            RequestAdditionalTime(50000);
            worker.EnableRaisingEvents = true;
            worker.BeginOutputReadLine();
            worker.BeginErrorReadLine();
            if (!startup.WaitOne(40000) || worker.HasExited || !ready)
                throw new InvalidOperationException("The FM Solutions LAN server did not start.");
        }
        catch
        {
            StopWorker();
            throw;
        }
    }

    private void StopWorker()
    {
        stopping = true;
        if (worker == null) return;
        if (!worker.HasExited)
        {
            try
            {
                worker.StandardInput.WriteLine("STOP");
                worker.StandardInput.Close();
            }
            catch (IOException) { } // The worker already closed its pipe.
            if (!worker.WaitForExit(30000))
            {
                worker.Kill();
                worker.WaitForExit();
            }
        }
        worker.Dispose();
        worker = null;
    }

    protected override void OnStop()
    {
        RequestAdditionalTime(35000);
        StopWorker();
    }

    protected override void OnShutdown()
    {
        StopWorker();
    }

    private static void Main()
    {
        Run(new LanService());
    }
}
