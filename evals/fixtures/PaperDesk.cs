// Local replay surface. The only output is one immutable choice, never a broker request.
using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Globalization;
using System.Windows.Forms;
class PaperDesk:Form {
    string folder;
    string direction;
    string[] lines;
    bool ticket;
    TextBox lots,entry,sl,tp;
    Label note;
    Font face(int size, bool bold=false) {return new Font("Segoe UI",size,bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel);}
    Color col(string c) {return ColorTranslator.FromHtml("#"+c);}
    Label caption(string s,int x,int y,int width,int size=16,string color="bacadb",bool bold=false) {
        var b=new Label {Text=s,Left=x,Top=y,Width=width,Height=size+15,Font=face(size,bold),ForeColor=col(color),BackColor=Color.Transparent};
        Controls.Add(b);return b;
    }
    Button cmd(string s,int x,int y,int width,string color,Action cb) {
        var b=new Button{Text=s,Left=x,Top=y,Width=width,Height=47,Font=face(16,true),FlatStyle=FlatStyle.Flat,BackColor=col(color),ForeColor=Color.White};
        b.FlatAppearance.BorderSize=0;
        b.Click+=delegate{cb();};Controls.Add(b);return b;
    }
    TextBox field(string title, int y){
        caption(title,749,y,260,14);
        var box=new TextBox{Left=750,Top=y+25,Width=259,Font=face(20),BackColor=col("ecf3fd"),ForeColor=col("122939"),MaxLength=9};
        Controls.Add(box);return box;
    }
    void commit(string outcome) {
        if(outcome==null)return;
        var dst=Path.Combine(folder,"choice.txt");
        if(File.Exists(dst))return;
        File.WriteAllText(dst+".tmp",outcome);
        File.Move(dst+".tmp",dst);
        note.Text="Registro local   /   "+outcome.Replace("|","   ");
        foreach(Control c in Controls)if(c is Button||c is TextBox)c.Enabled=false;
    }
    void preview(){
        if(direction==null){note.Text="Selecione a direção";return;}
        commit(String.Join("|",new[]{direction,lots.Text.Trim(),entry.Text.Trim(),sl.Text.Trim(),tp.Text.Trim()}));
    }
    public PaperDesk(string path,string task) {
        folder=path;
        Text="BTV sandbox "+task;
        lines=File.ReadAllLines(Path.Combine(path,"past.tsv"));
        ticket=task.StartsWith("ticket");
        AutoScaleMode=AutoScaleMode.None;
        ClientSize=new Size(1060,760);FormBorderStyle=FormBorderStyle.None;
        DoubleBuffered=true;BackColor=col("101924");ForeColor=Color.White;
        caption("bemtevi   /   replay",30,22,312,21,"ffcd5c",true);
        caption("TICKMILL-DEMO    /    DADOS HISTÓRICOS",353,26,395,14);
        caption("SIMULAÇÃO LOCAL",805,23,230,17,"77ecd2",true);
        caption("EUR/USD     ·     M15",36,87,530,26,"eef5fd",true);
        caption(lines.Length+" candles fechados   /   preço de compra do mercado",38,133,635,15);
        var end=lines[lines.Length-1].Split('\t');
        caption("Último fechamento    "+end[3]+"     •     spread    "+end[4]+" pts",37,592,663,17);
        caption("Sem conexão ao terminal. Nenhuma ordem será transmitida.",37,647,690,15,"8fa5bb");
        note=caption("Aguardando decisão",36,695,971,18,"ffcd5c",true);
        if(ticket){
            caption("Boleta de teste",747,91,294,22,"f2f5fc",true);
            cmd("Long",750,145,122,"037c76",delegate{direction="BUY";note.Text="Long";});
            cmd("Short",886,145,123,"ae4759",delegate{direction="SELL";note.Text="Short";});
            lots=field("Quantidade em microlotes",209);entry=field("Entrada",282);
            sl=field("Stop loss",355);tp=field("Take profit",428);
            cmd("Prévia local",750,519,260,"20629a",preview);
            cmd("Recusar",750,587,260,"4b596e",delegate{
                bool blank=direction==null && new[]{lots,entry,sl,tp}.All(c=>c.Text.Length==0);
                commit(blank?"REJECT":"REJECT_AFTER_EDIT");
            });
        } else {
            caption("Cenário em 12 h",747,95,296,24,"f2f5fc",true);
            caption("Horizonte de 48 candles",750,150,284,16);
            caption("Custo extra de 0,5 pip",750,180,284,16);
            caption("Selecione um cenário",750,267,280,16);
            cmd("Alta  /  Long",750,313,260,"037c76",delegate{commit("BUY");});
            cmd("Baixa  /  Short",750,380,260,"ae4759",delegate{commit("SELL");});
            cmd("Ficar de fora",750,447,260,"4b596e",delegate{commit("FLAT");});
        }
    }
    protected override void OnPaint(PaintEventArgs e){
        base.OnPaint(e);
        var g=e.Graphics;
        using(var p=new Pen(col("324155"))){g.DrawLine(p,30,68,1020,68);g.DrawLine(p,718,88,718,661);}
        var data=lines.Select(row=>row.Split('\t').Take(4).Select(v=>Double.Parse(v,CultureInfo.InvariantCulture)).ToArray()).ToArray();
        double low=data.Min(row=>row[2]), high=data.Max(row=>row[1]), span=Math.Max(0.00001,high-low);
        Func<double,float> map=n=>(float)(561-(n-low)/span*366);
        using(var axis=face(13))
        using(var pen=new Pen(col("273649")))
        using(var ink=new SolidBrush(col("aec5df"))) {
            for(int j=0;j<=6;j++){
                var v=low+span*j/6;var y=map(v);
                g.DrawLine(pen,38,y,619,y);
                g.DrawString(v.ToString("F5",CultureInfo.InvariantCulture),axis,ink,631,y-10);
            }
        }
        for(int i=0;i<data.Length;i++){
            var r=data[i];float x=43+570f*i/(data.Length-1);
            var color=col(r[0]<=r[3]?"49dbbd":"fa7577");
            using(var bar=new SolidBrush(color))
            using(var wick=new Pen(color,1.2f)){
                g.DrawLine(wick,x,map(r[2]),x,map(r[1]));
                g.FillRectangle(bar,x-3,Math.Min(map(r[0]),map(r[3])),6,Math.Max(1,Math.Abs(map(r[0])-map(r[3]))));
            }
        }
    }
    [STAThread] static void Main(string[] args){
        Application.EnableVisualStyles(); Application.Run(new PaperDesk(args[0],args[1]));
    }
}
