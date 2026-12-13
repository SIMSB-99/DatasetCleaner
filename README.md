# Dataset Annotation Tool

Local Streamlit tool with two interfaces: Validation (also used for initial filtering) and Blind annotation. There are no accounts or passwords. Only one task is active per browser session.

## Setup (first time)

Install [Miniconda](https://www.anaconda.com/docs/getting-started/miniconda/install) or Anaconda and [Git](https://git-scm.com/downloads) if needed. Open **Anaconda PowerShell Prompt** in the folder where you want the tool, then copy and paste:

```powershell
git clone --branch hybrid_validation_annotation_interface --single-branch https://github.com/SIMSB-99/DatasetCleaner.git
Set-Location -LiteralPath '.\DatasetCleaner'
conda create --name VLM4Context python=3.11 -y
conda activate VLM4Context
python -m pip install -r requirements.txt
python -m streamlit run App.py
```

If `VLM4Context` already exists, skip the `conda create` line. Keep the supplied dataset folder and CSVs on your computer; they are shared separately and are not downloaded from GitHub.

## Launch (after setup)

Open **Anaconda PowerShell Prompt**, go to your cloned `DatasetCleaner` folder (replace the example path), and run:

```powershell
Set-Location -LiteralPath 'C:\path\to\DatasetCleaner'
conda activate VLM4Context
python -m streamlit run App.py
```

Keep this terminal open while reviewing. Press **Ctrl+C** in the terminal to stop the app. To update an existing checkout of this branch, stop the app, run `git pull --ff-only`, then launch it again.

Use the sidebar selection, or open:

| Task | URL | Input | Identity | Export |
| --- | --- | --- | --- | --- |
| Initial filtering | http://localhost:8501/?mode=validation&task=filtering | Initial_Metadata.csv, or saved F1.csv | F1 | F1.csv |
| Label validation | http://localhost:8501/?mode=validation | Candidate_Metadata.csv, or saved RX.csv | R1, R2, R3, ... | RX.csv |
| Blind annotation | http://localhost:8501/?mode=blind | Annotation_Metadata.csv | A1, A2, ... | AX.csv |

Use the `hybrid_validation_annotation_interface` branch linked above. It includes filtering, label validation and blind annotation. The original interface remains on `label_validation_interface`.

## Use

1. Choose the interface and, for Validation, the task.
2. Upload its CSV, enter the flat PriVisE-Bench dataset directory, and click **Load images**.
3. Enter your assigned ID and click **Start / resume**. Saved review CSVs import decisions for their matching identity; existing local decisions take precedence over conflicting imported ones.
4. Use **Save & Next**. Resume starts at the first unfinished image. Use the compact view selector to revisit completed work, or click an Explorer thumbnail.
5. Export your single response CSV from the bottom of the sidebar. Export does not clear progress.

### Resume initial filtering from F1.csv

1. Open http://localhost:8501/?mode=validation&task=filtering.
2. Upload the supplied **F1.csv** to **Image / response CSV**. Use `Initial_Metadata.csv` for a fresh filtering task without saved CSV decisions.
3. Set **Dataset root directory** to the full local path of the extracted **PriVisE-Bench** folder containing the images directly, for example `C:\Datasets\PriVisE-Bench`. Do not select its parent folder or a CSV file.
4. Click **Load images**, enter **F1**, then **Start / resume**. Imported completed decisions are retained; the default **Unreviewed** view shows unfinished images. You can revisit saved decisions using **Reviewed** or **All**.
5. Choose **Keep**, **Unsure** or **Discard**, then **Save & Next**. When finished, download **F1.csv** from the bottom of the sidebar and send it back to the coordinator.

The currently supplied expanded F1 contains 7,900 images: 5,800 completed decisions and 2,100 unanswered images. These are counts for this supplied file, not application limits. Each local save preserves progress; exporting does not reset it. To continue on another computer, load your latest exported F1 with the same dataset. Preserve the supplied filenames: the CSV paths must match the image files. If you already have newer saved local decisions, those take precedence over conflicting CSV answers.

Filtering uses Keep / Unsure / Discard without displaying proposed reference labels. Its export converts Unsure to Keep. Label validation shows the proposed privacy/archetype pair and preserves Unsure distinctly. Only Keep from every designated reviewer qualifies for final retention in dataset creation.

Blind annotation starts without a preselected answer. Choose Private and one best-fitting archetype, or Non-private, which assigns Non-sensitive Locations automatically. It shows no collection tags, proposed labels or reviewer decisions. Share the label-free Annotation_Metadata.csv with annotators; separate URLs and hidden UI fields are not access restrictions on files.

## CSVs

The common image fields are:

```text
image_path,places365_category,places365_category_index,places365_image_path
```

Initial and candidate metadata add:

```text
privacy_label,archetype,candidate_type
```

These are proposed collection labels. `candidate_type` is `clear` or `challenging` for controls, blank for sensitive rows. Filtering and reviewing responses retain them:

```text
filterer_id,image_path,places365_category,places365_category_index,places365_image_path,privacy_label,archetype,candidate_type,decision
reviewer_id,image_path,places365_category,places365_category_index,places365_image_path,privacy_label,archetype,candidate_type,decision
```

Blind response export:

```text
annotator_id,image_path,places365_category,places365_category_index,places365_image_path,predicted_privacy_label,predicted_archetype
```

The `predicted_*` fields here are the human annotator's independent answers. Canonical privacy values are `private` and `not_private`. Archetypes use the existing canonical identifiers; Non-private requires `non_sensitive_locations`. Unfinished answers remain blank. Every supplied candidate is exported, including images not retained by validation. Blind ingestion can safely project image fields from richer candidate/combined-review CSVs, but distributing the label-free file is preferred.

All paths are relative; source paths, metadata and EXIF are hidden from the annotation presentation. Absolute paths, traversal, duplicate names, missing images and conflicting source mappings are rejected. CSV decoding is automatic, with UTF-8 and Windows-1252 support.

## Progress and local storage

Ignored `.local/` databases keep tasks separate:

- `filtering.sqlite`: F1 decisions.
- `validation.sqlite`: RX validation decisions.
- `blind_annotations.sqlite`: AX independent answers.

Optional overrides are `IMGQA_FILTERING_DB_PATH`, `IMGQA_VALIDATION_DB_PATH`, and `IMGQA_BLIND_DB_PATH`. Never point these at the original `image_qa.sqlite` or a protected backup. Existing research databases are not migrated by updating the code.

Identical image sets reconnect existing progress. Compatible supersets preserve responses, image IDs and presentation order, appending new images. Changed proposed validation labels require renewed validation only for affected images; unchanged compatible responses are carried forward and previous records remain available. Conflicting edits from another tab are rejected. Save or reset edits before switching modes or tasks.

The virtual Explorer never moves source files. Blind folders reflect only the active annotator's own answers.

## Verification

```powershell
python -B -m unittest discover -s tests -v
```

Tests use temporary images and databases, including Streamlit AppTest. No model inference or package installation runs automatically. Keep CSVs, databases, credentials and PLAN.md out of Git.
