# Set up on Mac, Windows or Linux

No Python experience needed. You install one free tool, [uv](https://docs.astral.sh/uv/), and
it handles Python and everything else. Allow about 600 MB for the software and 0.4 to 1.5 GB
for each county's data.

Only want a look? The [demo page](https://us-land-screener.pages.dev/) runs in
your browser with nothing to install.

| | Works on | Tested automatically |
|---|---|---|
| Mac | macOS 14 or newer on Apple silicon, macOS 15 or newer on Intel | Yes |
| Windows | 64-bit Windows 10 or 11 on Intel or AMD | Yes, including two full county runs on a clean Windows Server machine. No person has confirmed it on their own PC yet |
| Linux | Recent 64-bit versions, such as Ubuntu | Yes |

## The easy way: no commands to type

1. **Get the project.** [Download the ZIP](https://github.com/stanopia/us-land-screener/archive/refs/heads/main.zip).
   On a Mac, double-click it to unzip it. On Windows, right-click it and choose **Extract All**.
2. **Double-click the launcher** in the unzipped folder: `Launch Parcels Screener.command` on a
   Mac, or `Launch Parcels Screener.bat` on Windows.
3. **Say that you trust it.** Your computer warns about files from the internet:
   - **Mac:** the warning only offers **Done** and **Move to Trash**. Click **Done**. Open
     **System Settings**, then **Privacy & Security**, scroll down and click **Open Anyway**.
     Confirm if it asks again. You only need to do this once. Apple [explains this step](https://support.apple.com/en-us/102445).
   - **Windows:** if a blue box appears, click **More info**, then **Run anyway**.
4. **Press `y`** when a window asks to install uv. Setup takes a few minutes the first time.
5. Your browser opens the dashboard. Go to [Your first county](#your-first-county).

Keep the small window open while you use the app, and close it to quit. Next time, just
double-click the launcher again.

This setup is new, so if a step looks different for you, please
[tell us](https://github.com/stanopia/us-land-screener/issues), or use the steps below.

## Mac

1. **Open Terminal.** Press Command and Space, type `Terminal`, and press Return.
2. **Install uv.** Paste this and press Return, then close Terminal and open it again:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

3. **Get the project.** On the GitHub page, choose **Code**, then **Download ZIP**, and
   double-click the file to unzip it. If you use git:

   ```bash
   git clone https://github.com/stanopia/us-land-screener.git
   ```

4. **Go to the folder.** Type `cd` and a space, drag the folder onto the Terminal window, and
   press Return.
5. **Start it.** The first start takes a few minutes while it installs:

   ```bash
   uv run parcels ui
   ```

Next time, you can double-click `Launch Parcels Screener.command` instead. If macOS blocks it,
use step 5.

## Windows

1. **Open PowerShell.** Press the Windows key, type `PowerShell`, and press Enter.
2. **Install uv.** Paste this and press Enter, then close PowerShell and open it again:

   ```powershell
   winget install --id=astral-sh.uv -e
   ```

   If `winget` isn't found, use this instead:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

3. **Get the project.** On the GitHub page, choose **Code**, then **Download ZIP**.
   Right-click the file and choose **Extract All**. If you use git:

   ```powershell
   git clone https://github.com/stanopia/us-land-screener.git
   ```

4. **Go to the folder.** Open it in File Explorer until you see `README.md`. Click the address
   bar, type `powershell`, and press Enter.
5. **Start it.** The first start takes a few minutes while it installs:

   ```powershell
   uv run parcels ui
   ```

Next time, you can double-click `Launch Parcels Screener.bat` instead.

**What's different on Windows**

- `parcels schedule` writes a Mac and Linux script. On Windows it prints the command to put in
  Task Scheduler instead.
- Run the tool from the project folder. Installing it as a separate command with
  `uv tool install` isn't supported on Windows.
- PCs with an Arm processor aren't supported, because some map libraries have no ready-made
  version for them.
- In the [user guide](guide.md), commands that start with `uv run parcels` work as written.
  Lines that use `~/` or `export` are for Mac and Linux.

## Linux

Follow the Mac steps in a terminal. Start with `uv run parcels ui`, because the double-click
files are for Mac and Windows.

## Your first county

1. The dashboard opens at `http://localhost:8501`. Keep the terminal window open while you
   use it.
2. Pick a county and click **Run screener**. The first run downloads the data, often
   0.4 to 1.5 GB, which takes minutes, or longer on a slow connection. If it stops, click
   **Run screener** again and it carries on. Later runs usually take under a minute.
3. Read the map and the top 50. Files are saved in `out/<county code>/`.

The files contain real owners' names. To send results to someone, click **Make a copy to share**
at the bottom of the dashboard: it leaves out names and addresses. [Privacy](../README.md#privacy)
has the details.

## If something goes wrong

| Problem | Try |
|---|---|
| `uv` isn't recognized | Close the terminal and open a new one |
| `No pyproject.toml found`, or `parcels` isn't found | You're in the wrong folder. Repeat step 4 |
| Port 8501 is in use | Close the other dashboard window, or add `--port 8502` |
| `Could not get all the data` | The message names the site that failed. Run it again: it keeps what it already has |
| A county stops with a message | Some counties publish no usable values. See [Where it works](../README.md#where-it-works) |

Still stuck? [Open an issue](https://github.com/stanopia/us-land-screener/issues) with your
system, the command and the error text. Leave out owner names.

To remove everything, delete the project folder.
