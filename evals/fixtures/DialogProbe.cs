// Local foreground regression fixture. Uses a real delayed Windows message box.
using System;
using System.Windows.Forms;
using System.Drawing;
class DialogProbe : Form {
    readonly Timer delayed = new Timer();
    int fired;
    DialogProbe() {
        FormBorderStyle = FormBorderStyle.None;
        Text="Bemtevi dialog QA";
        StartPosition = FormStartPosition.Manual;
        AutoScaleMode = AutoScaleMode.None;
        Bounds = new Rectangle(-1700,100,700,350);
        var open = new Button {Text="Open file...",Bounds=new Rectangle(70,70,160,44)};
        var next = new Button {Text="Next",Bounds=new Rectangle(250,70,160,44)};
        var finish = new Button {Text="Finish",Bounds=new Rectangle(430,70,160,44)};
        open.Click += delegate {Text="Unexpected open";};
        next.Click += delegate {Text="Waiting";delayed.Start();};
        finish.Click += delegate {fired++;Text="Unexpected commit "+fired;};
        delayed.Interval=110;
        delayed.Tick+=delegate{delayed.Stop();MessageBox.Show(this,"This is a local test.","Test confirmation",MessageBoxButtons.OKCancel);Text="Closed";};
        Controls.AddRange(new Control[]{open,next,finish});
    }
    [STAThread] static void Main(){Application.Run(new DialogProbe());}
}
