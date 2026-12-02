# ShapeIn3D Workshop (App 2)

The Workshop helps a small workshop that 3D prints its own tools and spare parts. It keeps a list of the tools you made, a parts shelf with stock, a print log and the cost of each print. Kiro designs the part. The ShapeIn3D check decides if it can be printed.

## Quick start

1. Install ShapeIn3D as the root [README](../../README.md) says: run `setup.bat` on Windows or `sh setup.sh` on macOS and Linux from the repository root.
2. Start the Workshop from the repository root: `python my_apps/Workshop/main.py`. Use the `.venv` Python if your own `python` is older than 3.12.
3. Open `http://127.0.0.1:8750/` in your browser. It opens by itself unless you start it with `--no-browser`. To stop it, press Ctrl+C or run `python my_apps/Workshop/main.py --stop`.
4. Fill in the **Setup_Checklist**: the workshop name, the currency, your printers, your materials and your machine cost per hour. Each item is saved on its own. Costs show "not set" until you enter what they need.
5. **Open the example.** Pick an example from the chooser to see a checked tool and a checked spare part. Examples are read-only. Press **Make my own copy** to change one.
6. **Make a tool.** Describe the workpiece, how many you make and what the tool must do. Kiro designs it. Every tool shows the **Test_Piece_Tip**: print one test piece first. The clearance is built into the sizes, so a small test piece shows if the fit is right before you print the whole tool.
7. **Add a spare part.** Add it to the parts shelf with its name, how many to keep and how many are in stock. You must answer the safety question. A part that keeps people safe is never offered for printing.
8. **Reprint.** Press Reprint on a spare part, give the quantity and the reason, and print it. When it is printed, the Workshop writes one line to the print log and adds the quantity to your stock.
9. **Chat with Kiro.** Run `kiro-cli login` once in a terminal. If the Kiro CLI is missing, the page shows the install command. Without chat, the buttons copy their message and you paste it into Kiro's own window.

## What the Workshop checks

A part can be printed from the Workshop only when its check passes, the check is current, and it is not marked safety-critical. If not, the page says why and offers **Fix with Kiro**.

## Privacy

- The Workshop itself sends nothing off your computer. It listens only on `127.0.0.1`, your own machine.
- Your stock, costs, prices, Photos and print log are never sent to Kiro.
- Only the messages you send to Kiro in the chat leave your computer. They go through the Kiro CLI, with your own sign-in.
- Your data stays in files in this folder: `workshop.json`, `shelf.json`, `print_log.csv`, `photos/`, `tools/` and `parts/`.
