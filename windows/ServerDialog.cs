namespace TradeBotDesktop;

/// <summary>Asks for the bot server's address (first run, or TradeBot menu → Change server).</summary>
public sealed class ServerDialog : Form
{
    readonly TextBox box = new() { Dock = DockStyle.Top };
    readonly Label error = new() { Dock = DockStyle.Top, ForeColor = Color.Firebrick, AutoSize = true, Visible = false };
    public string? Server { get; private set; }

    public ServerDialog(string current)
    {
        Text = S.Get("server_title");
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = MinimizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        ShowInTaskbar = true;
        AutoScaleMode = AutoScaleMode.Font;
        Font = new Font("Segoe UI", 10f);
        ClientSize = new Size(520, 170);
        Padding = new Padding(14);
        box.Text = string.IsNullOrEmpty(current) ? "https://" : current;

        var ok = new Button { Text = S.Get("ok"), DialogResult = DialogResult.None, AutoSize = true };
        var cancel = new Button { Text = S.Get("cancel"), DialogResult = DialogResult.Cancel, AutoSize = true };
        var buttons = new FlowLayoutPanel { Dock = DockStyle.Bottom, FlowDirection = FlowDirection.RightToLeft, AutoSize = true };
        buttons.Controls.Add(cancel);
        buttons.Controls.Add(ok);
        ok.Click += (_, _) =>
        {
            Server = AppSettings.NormalizeServer(box.Text);
            if (Server == null) { error.Text = S.Get("server_bad"); error.Visible = true; return; }
            DialogResult = DialogResult.OK;
        };
        AcceptButton = ok;
        CancelButton = cancel;

        // Added in reverse: Dock=Top stacks the last-added control on top.
        Controls.Add(error);
        Controls.Add(new Panel { Dock = DockStyle.Top, Height = 6 });
        Controls.Add(box);
        Controls.Add(new Label { Text = S.Get("server_prompt"), Dock = DockStyle.Top, AutoSize = true, Padding = new Padding(0, 0, 0, 6) });
        Controls.Add(buttons);
        Shown += (_, _) => { box.Focus(); box.SelectionStart = box.Text.Length; };
    }
}
