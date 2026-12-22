# How Pocket compares

Checked on December 22, 2026. Star counts are from GitHub that evening. Numbers other projects publish are theirs, and I haven't rerun them.

## Two kinds of agents

Skydive, NOCA, freefall, cua, Opensky and DeskDive are programs. You install them on the computer they control. They can read its windows and buttons directly, so they're fast and exact.

Pocket, Violoop, espkvm and NanoKVM are boxes. They plug into the video output and a USB port, and the computer sees a monitor and a keyboard. That works on a locked work PC, a BIOS screen, a Linux box with no desktop agent or a machine that has crashed. The price is that a box only has the picture to go on.

## The boxes

| | Pocket V3 | [Violoop](https://pasqualepillitteri.it/en/news/25247/violoop-ai-box-mouse-keyboard-price-kickstarter) | [espkvm](https://github.com/espkvm/espkvm) | [NanoKVM-Go](https://itsfoss.com/news/sipeeds-nanokvm-go-crowdfunding/) |
|---|---|---|---|---|
| What it is | open code, common boards | a finished product, $399 on Kickstarter | open firmware, 835 stars | a finished product, from $69 |
| Main chip | ESP32-S3 and a USB HDMI dongle | its own AI box, 26 TOPS | ESP32-P4 and an HDMI chip | Sipeed's own board |
| Picture | 720p or 1080p, about 4 to 8 FPS (estimated, not run on the board yet) | 4K at 30 Hz | 1080p at about 20 FPS | 4K at 45 Hz |
| Has its own agent | yes, with Gemini | yes, local and cloud models | no, it gives tools to another agent | no, it gives tools to another agent |
| Who says yes to a risky step | a button on a separate node that shows the question | a button on the box, or its phone app | nobody | nobody mentioned |
| How it knows a step is risky | reads the words on the button itself, apart from the model | [reported](https://www.china-gadgets.de/violoop-plugin-ki-agent-pc-butler/?c_order=desc) to depend on its AI marking the step | it doesn't | it doesn't |
| Code | open | closed | open | not stated |

Violoop is the closest thing to Pocket, and it has far more behind it: 4,783 backers, a local model and a phone app. Pocket's answer is that you can read every line of it, build it from boards you can buy one by one, and hold the approval button in your hand on another desk.

espkvm is the better remote screen. At 1080p it's three to five times faster than what I expect from Pocket. It needs an ESP32-P4 board, which I can't buy in Tunisia, so Pocket uses the S3.

[KaiVM](https://devpost.com/software/kaivm) already did HDMI in and USB out with Gemini on a Raspberry Pi in January 2026. Pocket isn't the first of its kind.

## The programs

| | Stars | Runs on | When it asks |
|---|---|---|---|
| Skydive (OpenAI) | closed | Mac, Windows added since | before sending messages and permanent deletes |
| [freefall](https://github.com/walidboulanouar/freefall) | 39,866 | Mac, Windows and Linux in preview | before sends, deletes, payments and passwords, on the same screen |
| [cua](https://github.com/trycua/cua) | 36,798 | Mac, Windows, Linux, sandboxes | up to whoever builds with it |
| [NOCA](https://github.com/NVIDIA/NOCA) (NVIDIA) | 8,019 | a virtual machine it controls from a sandbox | set per tool by the researcher |
| [Opensky](https://github.com/saadkamal/opensky) | 7,346 | Mac, Windows, Linux | before it sends, buys, deletes, moves or records, on the same screen |
| [DeskDive](https://github.com/lymvista/DeskDive) | 5,282 | Mac, Windows, Linux | before risky actions, on the same screen, and it checks that a real mouse pressed the button |

## Where Pocket leads

- Nothing is installed on the controlled PC, and it works before Windows starts.
- The approval is a press on another device, away from the PC that is being controlled. Nothing on that PC can press it or cover it up, and the answer is signed over exactly what the node showed.
- The gate reads the button's words from the picture itself. A page that talks the model into calling "Delete" something else still gets stopped.
- It looks for the real mouse pointer before it presses, and reads the button again once the pointer is on it.
- Everything it sent is in a journal, written before it went out.

## Where Pocket is behind

- **It hasn't run on real boards yet.** Every number in the README is from a simulated PC.
- **No benchmark score.** NOCA reports 88.1% on OSWorld 1.0 and 44.4% on OSWorld 2.1. OpenAI says Skydive does an OSWorld 2.1 task in about 2 minutes instead of 11. Pocket has no OSWorld run, so nobody can say how it would do.
- **Slower eyes.** A program on the PC gets its picture in milliseconds. Pocket waits for the next captured frame, an estimated 0.12 to 0.25 seconds.
- **It can't read hidden structure.** Programs can ask Windows what a button is. Pocket works from pixels.
- **It depends on Gemini.** Skydive and Violoop bring their own models.
- **One person, no app.** Setting up means flashing boards and making keys. Skydive is a switch in ChatGPT.
