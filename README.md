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

Use **either venv or Anaconda**.

#### Option A: venv

With Python 3.11 installed:

```powershell
python -m venv VLM4Context
```

Activate on Windows PowerShell:

```powershell
.\VLM4Context\Scripts\Activate.ps1
```

Activate on macOS/Linux:

```bash
source VLM4Context/bin/activate
```

#### Option B: Anaconda

```powershell
conda create --name VLM4Context python=3.11 -y
conda activate VLM4Context
```

If the environment already exists, only run the activation command.

### 3. Install dependencies

```powershell
python -m pip install -r requirements.txt
```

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
| Blind annotation | http://localhost:8501/?mode=blind | Annotation_Metadata.csv | A1, A2, ... |

1. Upload the CSV and enter the full local path of the dataset folder containing the images.
2. Click **Load images**.
3. Enter your assigned ID and click **Start / resume**.
4. Make your decision and click **Save & Next**.
5. Download your response CSV from the bottom of the sidebar and return it to the coordinator.

For filtering, load the supplied **F1.csv** to restore existing decisions and continue with unanswered images. Use **Reviewed** or **All** to revisit saved decisions. Filtering exports convert Unsure to Keep; label validation preserves Unsure.

For blind annotation, select Private and one archetype, or Non-private, which automatically assigns Non-sensitive Locations.

Progress is saved locally. Exporting does not clear it. To resume filtering or validation on another computer, load your latest response CSV with the same dataset. Keep image filenames unchanged.

## Updating the tool

Stop the app, then run from the `DatasetCleaner` folder:

```powershell
git pull --ff-only
```

Launch the app again using the command above.
