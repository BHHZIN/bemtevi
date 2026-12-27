// Disposable Windows application for the two-client coordination test.
using System;
using System.IO;
using System.Drawing;
using System.Windows.Forms;
class TeamTarget : Form {
    TeamTarget(string label, string receipt) {
        Text = label;
        FormBorderStyle = FormBorderStyle.None;
        AutoScaleMode = AutoScaleMode.None;
        ClientSize = new Size(640, 380);
        BackColor = Color.FromArgb(239, 246, 250);
        var title = new Label { Text=label, Left=35, Top=28, Width=560, Height=60,
            Font=new Font("Segoe UI",23,FontStyle.Bold) };
        var button = new Button { Text="Alternar cor", Left=80, Top=135, Width=460, Height=94,
            Font=new Font("Segoe UI",17), FlatStyle=FlatStyle.Flat, BackColor=Color.White };
        var status = new Label { Text="Pendente", Left=80, Top=266, Width=480, Height=60,
            Font=new Font("Segoe UI",16) };
        button.Click += delegate {
            File.AppendAllText(receipt,"ok\n");
            bool green=BackColor.B!=217;
            status.Text=green?"Cor verde":"Cor inicial";
            BackColor=green?Color.FromArgb(191, 246, 217):Color.FromArgb(239, 246, 250);
        };
        Controls.Add(title); Controls.Add(button); Controls.Add(status);
    }
    [STAThread] static void Main(string[] args) {
        Application.EnableVisualStyles();
        Application.Run(new TeamTarget(args[0], args[1]));
    }
}
