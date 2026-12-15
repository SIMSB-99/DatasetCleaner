# Dataset Annotation Tool

A local Streamlit application for image filtering, label validation and blind annotation.

## Installation

### 1. Clone the repository

Open a terminal. For Anaconda, use **Anaconda PowerShell Prompt**.

```powershell
git clone https://github.com/SIMSB-99/DatasetCleaner.git
cd DatasetCleaner
```

### 2. Create an environment

**Python 3.11 (64-bit) is recommended for compatibility with the pinned dependencies.** Do not use the latest Python version by default.

Use **either venv or Anaconda**. You do not need both.

#### Option A: venv

If Python 3.11 is not already installed, download and install it from https://www.python.org/downloads/ or use the appropriate package manager for your OS.

On Windows, you can also install it using PowerShell:

```powershell
winget install -e --id Python.Python.3.11
```

Restart your terminal after installation. You do not need to uninstall other Python versions.

**Windows (PowerShell):**

```powershell
py -3.11 -m venv VLM4Context
.\VLM4Context\Scripts\Activate.ps1
```

If PowerShell blocks environment activation, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

Then retry the activation command.

**macOS/Linux:**

```bash
python3.11 -m venv VLM4Context
source VLM4Context/bin/activate
```

#### Option B: Anaconda

Open Anaconda PowerShell Prompt on Windows, or a Conda-enabled terminal on macOS/Linux.

```bash
conda create --name VLM4Context python=3.11 -y
conda activate VLM4Context
```

If the environment already exists, only run the activation command.

### 3. Install dependencies

Before installing dependencies, verify that the correct Python version is active:

```bash
python --version
```

The output should be `Python 3.11.x`.

If a different version is displayed, recreate the environment using Python 3.11 before proceeding.

Install the dependencies:

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Verify that the dependencies were installed correctly:

```bash
python -m pip check
```

If installation fails with a wheel-building or metadata-generation error, first verify that you are using Python 3.11 (64-bit).

### 4. Run the app

```powershell
python -m streamlit run App.py
```

The app opens at http://localhost:8501/. Keep the terminal open while using it. Press **Ctrl+C** to stop.

For later sessions, open the `DatasetCleaner` folder, activate your environment and run the same launch command.

## Using the tool

Dataset images and CSVs are provided separately.

| Task | URL | CSV | Assigned ID |
| --- | --- | --- | --- |
| Initial filtering | http://localhost:8501/?mode=validation&task=filtering | Initial_Metadata.csv or saved F1.csv | F1 |
| Label validation | http://localhost:8501/?mode=validation | Candidate_Metadata.csv or saved RX.csv | R1, R2, ... |
| Blind annotation | http://localhost:8501/?mode=blind | Candidate_Metadata.csv or Annotation_Metadata.csv | A1, A2, ... |

1. Upload the CSV and enter the full local path of the dataset folder containing the images.
2. Click **Load images**.
3. Enter your assigned ID and click **Start / resume**.
4. Select your answer and click **Next →** to save it and advance.
5. Download your response CSV from the bottom of the sidebar and return it to the coordinator.

All Home interfaces show the supplied privacy label, archetype and Places365 location above the answer controls. Missing source labels display **Not supplied**. The annotation interface displays labels from Candidate_Metadata.csv separately from the annotator's own answers and does not preselect them. Showing proposed labels means this collection is not blind, despite the existing Blind annotation interface name. Source labels are retained in memory for the running Streamlit process; re-upload the CSV after restarting that process. Annotation Explorer folders continue to reflect only the annotator's own answers.

In initial filtering and label validation, **K = Keep**, **U = Unsure**, and **D = Discard** immediately save the displayed image and advance. Mouse selection plus **Next →** still works. Shortcuts are ignored while typing, in dialogs, with modifier keys, or while a shortcut save is pending; holding a key does not label multiple images. Shortcuts are active only on the review Home view, not in annotation or Explorer.

For filtering, load the supplied **F1.csv** to restore existing decisions and continue with unanswered images. Use **Reviewed** or **All** to revisit saved decisions. Filtering exports convert Unsure to Keep; label validation preserves Unsure.

For blind annotation, select Private and one archetype, or Non-private, which automatically assigns Non-sensitive Locations.

In filtering and validation, selecting a decision does not refresh the page; **Next →** saves it. Navigating away before clicking Next discards the unsubmitted selection. In blind annotation, changing privacy or archetype refreshes only the answer panel, keeping the image steady. Progress is saved locally. Exporting does not clear it. To resume filtering or validation on another computer, load your latest response CSV with the same dataset. Keep image filenames unchanged.

### Returning after sleep or refreshing the browser

Keep the same browser tab/URL, including its automatic `workspace` parameter. While the Streamlit terminal process is running, the tool remembers your loaded dataset, directory, ID and source labels and restores them after reconnecting. Saved responses resume from the first unfinished image; unsubmitted selections are not saved. A new workspace or an explicit interface/task switch uses its own setup. After stopping and restarting Streamlit, load the CSV, directory and ID again; saved decisions remain in local storage.

Explorer shows folders and counts first. Image thumbnails load in small batches as you scroll inside a folder; there are no page buttons. Clicking a thumbnail opens that image in Home.

## Updating the tool

Stop the app, then run from the `DatasetCleaner` folder:

```powershell
git pull --ff-only
```

Launch the app again using the command above.
