# Security and privacy

## Before sharing

Start with **Observe** and an empty workspace. Close sensitive documents, hide notifications and check the destination shown above the prompt. Screens are sent to the model before you review the proposed input. A model can be misled by instructions displayed in a window. Read proposed actions, especially before sending messages, making purchases, deleting data or typing into a terminal. Do not share login or password screens.

- **Desktop prompt** sends the selected screen image, task and recent actions to the chosen endpoint on each step. The endpoint may keep any of these. Use a model server you trust. HTTP is limited to loopback addresses. Remote endpoints require HTTPS or a tunnel terminating on loopback. Redirects are rejected. Keep authorization values in the process environment. Never put them in a URL, an issue or a screenshot.
- **Local agent** shares images and OCR with the paired process and its descendants. The agent's own provider and tools may see that data. Pair only a process you recognize. Do not select a long-lived terminal server or session manager. The CLI accepts text on standard input with `type -` to avoid putting it in command arguments.
- **Remember GNOME sharing** is off initially. Turning it on asks GNOME to reuse the screen choice. Screen-only and remote-control grants are separate. Uncheck the box to discard the app's local restore data. A portal grant does not pair an agent. No agent connection or new model task starts on login.

## Private desktop permissions

A private desktop separates display input and clipboard. It is not a virtual machine. Review the [permission details](README.md#private-desktop-settings) before sharing. The default has a private home and network namespace. Shared directories are writable. Full desktop with home access lets programs read or modify your account data. Enabling networking exposes the host network and local services. Single and selected app modes limit program execution but cannot guarantee isolation from the features of an allowed application. The model may retain screenshots or relay data independently of the desktop network setting.

Requiring the viewer gates new model input. It does not stop running commands or independent agent activity. Stop the task and end the desktop when you finish. Avoid sensitive data in the guest. Shared and private desktop sessions and pairings have no automatic time or idle limit by default. Choose session and inactivity limits from Settings. End them explicitly after use. Closing the app ends its private desktops.

## Telegram and Hermes

The optional Telegram panel shares only its own private display. It contacts the local gateway or the SSH alias selected by the desktop owner. Check that destination, the sender ID suffix and the pairing code in a direct message you initiated. The gateway and model provider can receive text and screenshots, including in Observe mode. Keep sensitive content off the display.

The relay accepts the current user service's gateway process over a private Unix socket. The plugin binds the request to the Telegram user, chat, topic and Hermes session using gateway context. This assumes a trusted gateway, plugins and user account. A compromised gateway or other tools acting as your user can act independently of the panel.

Minimizing the viewer pauses new input. Closing the viewer or disconnecting revokes the pairing. Use the **OpenSky Telegram** panel to stop its desktop independently of the main OpenSky app. Neither disconnecting nor closing the viewer cancels programs already running. Save work and choose **Stop desktop** when done.

## Local agent profiles

Each local profile has its own socket and temporary screenshot directory. Names and profile settings persist across restarts. A name selects stored files and preferences. Approval still binds to a running process for one task. Verify the program and PID every time. Avoid pairing a shared process that owns multiple agents. Different profiles run under the same Linux account, and any home or shared folders you expose can overlap.

## Stop and recovery

Restore the window and press **Stop** or **Escape**, or end sharing from GNOME's panel. The launcher also has a Stop action. Cancellation prevents subsequent input. An already submitted network request can still complete. Stopping cannot reverse earlier actions. Review anything changed by an interrupted task before resuming.

Monitor selection filters the image and pointer coordinates. **Keyboard input still goes to the focused window across the desktop.** The first-click check in a restricted view does not guarantee focus. Avoid changing windows while a task runs. Choose Observe or Annotate when input is unnecessary.

## Implementation review

The initial maintainer review covered endpoints, portal grants, the local agent socket, model input validation, the overlay process and installation.

* Model replies must be a single recognized JSON action. Coordinates and sizes are bounded. On both desktop types, consecutive inputs can reuse the original observation by default while the screen and control remain stable. You can opt into stricter checks in Settings. Significant image changes or a change of control require a fresh look. Subtle changes can go undetected. There is no model-provided shell execution API. Desktop input can still operate a terminal or interact with applications with your privileges.
* The local Unix socket exists only during pairing and the active task. Approval is tied to a Linux user, process ancestry and process start time. The bridge checks each command. It does not accept network connections. Processes with the same user account are not isolated from each other.
* The agent's latest PNG is stored in a private temporary runtime directory. Normal disconnection removes it. A crash can leave files until logout. Prompt mode keeps images in memory. The app does not write a screen or action history. External agents, model servers and system diagnostics have their own policies.
* Install the app as your ordinary desktop user. Only the distribution package manager needs elevated privileges. Review changes before updating. The project has not had an independent audit.

## Reporting

Use the repository's **Security → Report a vulnerability** form for sensitive issues. Provide the version, affected component, observed impact and a minimal reproduction with invented data. Keep authentication values, runtime files and private screenshots out of reports.
