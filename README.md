# OpenSky Wayland

**Give an AI agent its own Linux desktop, or let it work alongside you on yours.**

OpenSky Wayland lets AI agents use graphical apps on GNOME. An agent can read the screen, open apps, navigate menus, click, drag, scroll, type and use keyboard shortcuts. It can work across several apps, even when they have no automation API.

For example, ask an agent to compare a PDF invoice with a spreadsheet, flag mismatched amounts and save a corrected copy. With a private desktop, you can keep using your own mouse and keyboard while the agent works.

- **Give the agent a private desktop.** Choose one app, a set of apps or a full desktop. Decide which folders to share and whether apps can reach the network. Watch in a separate window, [take over](#take-over-a-private-desktop) to make a change, then return control.
- **Work together on your screen.** Share one or two monitors. Ask the agent to explain a dialog, circle a field, write a note on screen or carry out the next steps. You can click through its drawings.
- **Choose how much control to give.** [Review](#choose-how-much-control-to-give) each action before it happens, limit the agent to observing or drawing, or let it work under your supervision in Auto mode.

Connect an [OpenAI-compatible vision model](#configure-a-model), [pair an existing agent](#use-an-existing-agent) through the local command line, or give [Hermes a private desktop through Telegram](#optional-telegram-pairing-with-hermes).

![OpenSky highlights an invoice error, shows the calculation and edits the total](docs/demo.gif)

This 15-second demo uses the real OpenSky overlay on a test display. The invoice is fictional, the actions are scripted and the steps sidebar was added for the demo.

[Quick start](#quick-start) · [Private desktop setup](#private-desktop-settings) · [Watch the MP4](docs/demo.mp4) · [Agent skill](skills/opensky-wayland/SKILL.md) · [Security and privacy](SECURITY.md)

## Quick start

This release targets Ubuntu 26.04 with GNOME on Wayland. You need a running vision model with an OpenAI-compatible Chat Completions endpoint, or a local agent that can run a CLI and read images. The installer includes no model weights.

```bash
git clone https://github.com/DRawson5570/opensky-wayland.git
cd opensky-wayland
./install.sh
```

Run the installer as your desktop user. It checks Ubuntu packages and uses sudo for missing dependencies only. On another distribution with the dependencies already present, try `./install.sh --no-deps`. Other desktops and distributions are untested.

1. Open **OpenSky Wayland** from the applications menu or run `~/.local/bin/opensky-wayland`.
2. Select **Edit endpoints** and enter the URL and model ID served by your vision model. Save, then click the refresh icon.
3. Start with **Observe** on a non-sensitive screen. Ask “What window is open?” and choose **Share screen & run**.
4. Try **Annotate** with “Circle the search box and write a note next to it.” Click through the drawings normally. Use **Clear screen markings** to erase them.

### Run another controller

Choose **New controller** in the title bar or launcher menu, or run `~/.local/bin/opensky-wayland --new`. Each additional controller starts idle and requests its own GNOME permission for personal screen sharing. For simultaneous private desktops, choose a different model or [local agent profile](#use-an-existing-agent) in each window. Each local profile supports one pairing and one private desktop at a time.

Use **Stop** or **Escape** in the window handling the task. The launcher’s Stop action targets the main window. Closing an extra controller ends only its own local desktop. Save any work first. The Telegram panel runs independently.

At startup, private desktops check that Openbox has mapped the wallpaper and app bar. The worker restores missing windows and verifies the app bar has rendered before reporting ready.

## Global settings

Use the gear in the main window’s title bar. Choose **Global defaults** or a specific model, then choose **Private desktop** or **Shared desktop**. Each model setting can follow the global value or override just that field. Selecting **None** for a model disables that timer even when the global setting has a limit. **Reset this tab** restores the built-in values on the current global tab. **Use global defaults** clears overrides on the current model tab. **Save settings** saves all edited tabs. Cancel discards pending changes.

All timers default to **None** on both desktop types. Use **Stop** when finished, especially on a personal display. Existing sessions keep their settings.

| Setting | Effect |
| --- | --- |
| Observation expiry | Requires a new observation after the chosen interval. Inputs do not reset its age. |
| Idle disconnect | Ends an established agent connection after inactivity. |
| Session duration | Caps the connection or task even when active. Leaves the desktop and apps running. |
| Fresh look for each input | Off by default on both desktop types. Enable it if you want to restrict each observation to one input. Review still asks about every action. Significant changes to the image or a transfer of control still invalidate stale input. |
| Screenshot resolution | Automatic, small or high. A single `look small` or `look high` overrides the default for that observation. |
| Coordinate grid | Off by default. Add `grid` or `clean` to a look command to override once. The overlay is only in the returned image. |
| Pause after input | Wait between 0 and 2000 ms for the app to respond. The default is 550 ms. |
| Require viewer by default | Starts the viewer checkbox enabled in private desktop settings. Review that checkbox when starting a desktop. |
| Viewer refresh | Delay between viewer frames. Shorter delays use more resources. |
| Close private desktop | Optional lifetime for a desktop created from private desktop settings. Closing ends its apps and discards unsaved work and private temporary files. |

Connection settings apply at the next connection. Desktop lifetime, viewer defaults and refresh settings apply to new displays. Pairing timeouts, cancellation, authorization and checks for a live viewer operate independently of these preferences.

OpenSky saves preferences in `~/.config/opensky-wayland/preferences.json`. A model profile is identified by endpoint, model and name. Each named local agent has separate shared and private settings. The original local settings apply to **Default (unnamed)**. Automatic resolution uses the original capture size.

## Private desktop settings

Choose **Private desktop settings** after selecting an endpoint or Local agent. Select a preset and review the permissions. **Start & watch** opens a separate desktop. Then run the task or pair your agent as usual. Starting the display does not authorize an agent. Review, Observe, Annotate and Auto still apply. The endpoint selection stays fixed until you end the desktop.

On Ubuntu 26.04 amd64 install the optional desktop dependencies before first use. Run `./install-private.sh` from the checkout if you prefer a user-local Openbox installation instead of installing the system window manager. Use a system with Landlock enabled.

```bash
sudo apt install bubblewrap xvfb xauth xdotool x11-xserver-utils dbus-daemon gir1.2-gtk-3.0 openbox gedit gnome-calculator evince libreoffice-writer libreoffice-calc gnome-terminal libwebkit2gtk-4.1-0
```

Each model and local agent profile has its own presets and persistent files under `~/.local/share/opensky-desktops/profiles/<profile>/OpenSky/Files`. The default local profile uses `Agent`. Named profiles use generated folder IDs. Select **Open viewer** to show the private desktop in its own window. Selecting it again brings that same window forward. Press F11 for full screen. Ending a desktop or closing its controller closes its apps. Its saved files remain available next time.

### Take over a private desktop

Choose **Open viewer** and click **Take over**. The button changes to **Return control**. Click inside the picture to type, send shortcuts, scroll, right-click or drag. The pointer follows the displayed image even after resizing. Press **F11** to enter or leave full screen. While the picture has keyboard focus, **Esc** and **Ctrl+W** go to the private desktop.

While you have control, OpenSky blocks new model input. Select **Return control** when you’re done. The model must observe the screen again before acting. Minimizing or closing the viewer also releases manual control. The live viewer requirement and Telegram pairing rules still apply.

### Desktop settings

- **Single app** launches one chosen app automatically. **Selected apps** makes the checked apps available on the top bar. These modes reject other launcher requests and limit executable files for each launched app and its descendants using Landlock. Some features need extra helpers and may be unavailable. Writer and Calc share the same office executable, so their internal document types are not separate security boundaries.
- **Full desktop** enables **More apps** and allows additional programs. The **Terminal** checkbox is a shortcut in this mode. Turning off the shortcut cannot prevent other full desktop apps from launching a shell.
- **Private folder** persists files saved under `/home/crew/Files`. **Selected folders** also mounts up to 12 existing non-hidden home subdirectories under `/home/crew/Shared`. These are writable. **Home directory** requires Full desktop and exposes the account’s files, including hidden data. Changes affect the original files. Treat home access as granting the account’s privileges.
- **Network access** shares the host network, including local services and the LAN, with all guest apps. The Browser shortcut uses a fresh private WebKit session. Disabling network access isolates the guest network. This setting has no effect on your model endpoint or external agent tools.
- **Require live viewer** gates new model input on recent viewer frames. Closing the viewer pauses input. Minimizing or losing the feed also pauses input after a short delay. Reopen the viewer to resume with a fresh observation. It cannot tell whether you are paying attention. Commands already submitted, other app activity, and independent agent tools can continue. End the desktop to stop its programs. Save first.

**Temporary files** belong to the private display. Its `/tmp` is separate from the host’s `/tmp` and disappears when that display stops. Use the same home subfolder on both sides when Home directory access is enabled. With a private home, use `/home/crew/Files` or a selected folder instead.

By default, a connected agent can send consecutive inputs on either desktop after one `look` or `read`. The app compares the current display with that original observation before each input. A significant change or a change of control requires a new look. Private desktop observations and connections have no age or inactivity limit by default. Stop the task or end the desktop explicitly when finished. Review still asks for each approval.

Choose the narrowest access that fits your task. Single app mode limits available executables but cannot constrain every feature, file operation or macro inside an allowed application. The display has its own windows, mouse, keyboard and clipboard. It cannot import existing windows. Apps that require a personal desktop service, a specific GPU or a different runtime may not work.

## Choose how much control to give

| Mode | What happens |
| --- | --- |
| **Review** (default) | See the proposed action and a preview. Approve each new drawing or input. |
| **Observe** | Read the shared screen. No drawing, typing or clicks. |
| **Annotate** | Add circles, arrows, pointers, highlights, handwriting and labels. No keyboard or mouse access. |
| **Auto** | Click, drag, scroll, type, use shortcuts and annotate without step-by-step approval. Supervise the session. |

**Stop** from the app or GNOME sharing indicator. Escape works when the app has focus. From a terminal, use `/usr/bin/gapplication action io.github.DRawson5570.OpenSkyWayland stop`.

Review and Auto can operate real applications. **Keyboard input goes to the focused window**, which can be on another monitor. Sharing sends screen contents to the selected endpoint or paired agent. Read [the security notes](SECURITY.md) before enabling input.

**Shared** uses every monitor approved in GNOME, up to two. **Left** and **Right** select one from a horizontal pair. **Both** requires both. When using two monitors the model sees them side by side. The picker determines the view for the whole task. Each task ends its screen session. **Remember GNOME sharing** is optional and off by default.

## Configure a model

Edit `~/.config/opensky-wayland/models.json`. This file is a list, so a local server and a second server reached through an SSH tunnel can appear together.

```json
[
  {
    "name": "Local",
    "base_url": "http://127.0.0.1:8080/v1",
    "model": "local-vision",
    "coordinates": "pixels"
  },
  {
    "name": "Workstation",
    "base_url": "http://127.0.0.1:8081/v1",
    "model": "remote-vision",
    "coordinates": "normalized",
    "json_mode": true
  }
]
```

Replace the example IDs with the IDs your servers accept. The app appends `/chat/completions` and sends PNG data URLs. The model must return a single JSON action in the message content. See [the action prompt](app/actions.py) and [drawing vocabulary](app/ink.py).

- Use `pixels` for screenshot pixel positions or `normalized` for integer coordinates from 0 to 1000. A wrong scale can make clicks miss their target.
- Set `json_mode` to true only if the endpoint supports JSON object response format.
- For remote inference, use HTTPS or forward a loopback port from a trusted machine, for example `ssh -N -L 127.0.0.1:8081:127.0.0.1:8080 your-ssh-alias`. The app never starts or switches models on the server.
- If authentication is required, add `"key_env": "OPENSKY_VISION_KEY"` to that entry. Set the value in the environment used to launch the app. Keep the value out of the configuration file and Git.

## Use an existing agent

1. Choose **Local agent**. Keep **Default (unnamed)** for an existing setup, or click **New profile…** and enter a name such as `Evening Star`. Names are case-sensitive. Use the refresh button to load profiles created in another window.
2. Choose the mode. For a separate desktop, open **Private desktop settings**, choose the permissions, click **Start & watch**, then **Pair in private desktop**. For your own screen, choose a monitor and click **Pair local agent**.
3. Have the agent read [SKILL.md](skills/opensky-wayland/SKILL.md), installed at `~/.local/share/opensky-wayland/SKILL.md`. Ask it to run the command shown in the waiting window from its own shell. Verify the profile, program, PID, scope and mode before approving. Choose a persistent process dedicated to that agent. The model may run remotely, but the CLI runs on the desktop host.
4. For another agent, open **New controller**, select a different profile and repeat. Each pairing has its own local socket, approval, latest screenshot and Stop control.

For a named profile, include the same name on **every** command. For example, the agent runs these commands one at a time.

```sh
~/.local/bin/opensky-wayland-agent --agent 'Evening Star' start
~/.local/bin/opensky-wayland-agent --agent 'Evening Star' status
~/.local/bin/opensky-wayland-agent --agent 'Evening Star' look small
~/.local/bin/opensky-wayland-agent --agent 'Evening Star' finish
```

For the unnamed profile the original `opensky-wayland-agent start` still works. If the immediate parent is a temporary shell, append the persistent process ID after `start`. Sharing a profile name reuses its stored files and settings. It never substitutes for approval.

A pairing lasts one task. A pairing stays open until the agent exits, disconnects, reaches a configured limit or you stop it. The CLI supports image and OCR observations. No network listener, startup service or permanent agent grant is installed.

## Click feedback and close-ups

A click, double-click or right-click reports `visual_change` after the configured input delay. `changed` means the new picture differs near the click or across the display. `unchanged` means no clear difference was detected. `unknown` means the check was unavailable. An animation can change the picture, and a successful action can be invisible. Check the expected result before repeating an action. A refused input returns an error and stops a shell chain joined by `&&`. Check focus before sending text or shortcuts.

For fine targets in a paired console, try this sequence. Run each command separately using the same client.

1. Request `look small grid` and inspect the preview.
2. Request `detail 100 80 200 100` to see a rectangle starting at (100, 80) in that preview. Stay inside one monitor. The close-up comes from the full capture behind the preview and fits within 960 × 540 pixels.
3. When the response includes an `input` hint, use `detail click X Y`, `detail right X Y` or `detail double X Y`. Measure X and Y inside the returned image, starting at its own top left. The app maps the point back to the correct display. A plain click is rejected while a close-up is active.
4. After a close-up click, ordinary inputs use the original overview again. You can continue while it remains valid. In Observe or Annotate mode, or with older clients that lack the input hint, the crop is read-only.

After two nearby clicks of the same kind with no visible change, the next ordinary or small view automatically magnifies that area if it still looks unchanged. The response includes `automatic: true` and `quality: detail`. A direct model gets a close-up with instructions in its next observation. No extra click is sent. Use `look high` in the console to skip the close-up. A new full view cancels the old crop. Review approvals, control handoffs and checks for a changed screen still apply.

## Optional Telegram pairing with Hermes

Use **OpenSky Telegram** to give a Hermes agent in one Telegram direct message access to a separate private desktop. You choose the apps, file access, network access and control mode. The viewer must stay visible. This panel runs independently of the main OpenSky window. See the [security notes](SECURITY.md#telegram-and-hermes) before pairing.

### Set up the gateway

Install OpenSky and the [private desktop dependencies](#private-desktop-settings) on the desktop computer. The gateway needs Linux with Python 3.9 or later, pidfd support and a working Telegram integration running as the user service `hermes-gateway.service`. This integration uses the default Hermes home and the gateway process must run the tool itself.

On the gateway machine, from this checkout, install the optional plugin and [agent skill](hermes_opensky/SKILL.md) as the gateway user.

```bash
plugin="$HOME/.hermes/plugins/opensky-telegram"
skill="$HOME/.hermes/skills/linux/opensky"
install -d -m 700 "$plugin" "$skill"
install -m 600 hermes_opensky/{plugin.yaml,__init__.py,relay.py} "$plugin/"
install -m 600 hermes_opensky/SKILL.md "$skill/"
```

Add `opensky-telegram` to the existing `plugins.enabled` list in `~/.hermes/config.yaml`. Keep the other entries. If you restrict Telegram toolsets, include `opensky_telegram`. Restart the gateway when idle. To check compatibility, run `hermes_opensky/check.py` in a separate process using your Hermes Python environment with the Hermes source directory on `PYTHONPATH`. The check uses synthetic session data. It verifies tool discovery and direct-message identity without sending chat messages.

OpenSky uses the local account by default. For a remote gateway, configure a trusted SSH host alias with noninteractive login and a verified host key. On the desktop computer, put just the alias on one line in `~/.config/opensky-wayland/hermes-host`. Use SSH configuration for the username, port and key. Remove the file to return to local mode. The app starts the relay when connecting. No inbound network port is needed.

### Pair and change modes

1. Open **OpenSky Telegram** or run `~/.local/bin/opensky-wayland-telegram`. Choose **Desktop settings…**, **Notes only**, then **Start & watch**. Confirm the destination next to **Ready**.
2. In a direct message, ask Hermes to use the opensky skill and request pairing with `opensky_desktop` and action `start`. Match the six digits with the panel and check the sender ID suffix. Decline unexpected requests. Codes expire after two minutes.
3. Choose **Control mode** on the code screen. Each pairing starts in **Review**, which asks **Allow once** for individual actions. For supervised input without repeated prompts, select **Auto** and click **Allow session · Auto**. Confirm the header shows **Telegram connected · Auto**. Tell Hermes to check status and continue.
4. Use **Disconnect** or press **Escape** in the pairing panel to revoke access. To change modes, click **Connect Telegram** and request a fresh code. Your apps stay open. A new Hermes session also needs a new pairing.
5. Save work before choosing **Stop desktop**. Files saved to the default private folder persist under `~/.local/share/opensky-desktops/profiles/Hermes/Hermes/Files`. Temporary files disappear when the desktop ends.

## Optional voice input

For local English dictation, install faster-whisper in a separate environment and cache its `base.en` model. Set `OPENSKY_VOICE_PYTHON` to that environment's absolute Python executable, then launch the app from the same environment. Recording uses `pw-record`. Click the microphone, speak, then click **Transcribe**. Check the editable text before submitting.

## Tests

```bash
/usr/bin/python3 -B -m unittest discover -s app -v

# Include the click-through check on a private display (requires xvfb, xauth, xdotool and python3-tk).
OPENSKY_XVFB=1 xvfb-run -a -s '-screen 0 800x500x24' /usr/bin/python3 -B -m unittest discover -s app -v
```

To include the disposable private desktop tests, install the private desktop dependencies and set `OPENSKY_GUEST_TEST=1` alongside `OPENSKY_XVFB=1` in the command above.

For a separate, interactive hardware check, run `/usr/bin/python3 app/check_desktop.py`. It requests real GNOME sharing, draws temporary marks, clicks a test button and types into its own test window. Keep the test window focused. No model is contacted.

Annotations use a separate PyQt6 overlay on XWayland. The GNOME and XWayland screen geometries must match. Direct tasks stop after 80 steps or four identical non-scroll results. Marks expire 90 seconds after success. Model replies can be wrong, and the screen can change between observation and input.

## License

[MIT](LICENSE) for the code in this repository. System packages, model servers, weights and fonts are supplied separately under their own licenses.
