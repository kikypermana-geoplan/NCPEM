# NCPEM 1.1.0 | National Coastal Provincial Evidence Matrix

Kiky Permana Setiawan • kikypermana@umbjm.ac.id • GPL-2.0-or-later • Experimental
QGIS 3.40–3.99 with Processing. This standalone extension includes NCAI 1.0.0 and a reviewed-input implementation of the NCPEM v2.3 analysis. The plugin version and dataset version are independent.

## Reproduce the study
1. Install the plugin ZIP through Plugins → Manage and Install Plugins → Install from ZIP. Enable Processing. Restart QGIS after upgrading.
2. Extract the private research archive locally. Keep research data out of the public software repository.
3. In the Processing Toolbox, select NCPEM → 02–10 · Build matrix and sensitivity report. Choose the input folder containing the five reviewed CSV files listed below. For an additional check, select 01_desa_coastal_inventory.csv from the research archive.
4. Review baseline categories and ReCZ changes before checking the confirmation box. Select an output folder and run the algorithm. Each run creates a separate subfolder.
5. Inspect report.html and manifest.json. Open matrix.csv through Vector → NCPEM → Open CSV. To map the results, select a polygon layer with BIG province codes.
6. For a new inventory, run NCAI in the Processing Toolbox with village boundaries and coastline data. Use a 100 m tolerance to reproduce the study screening. Update the audit, BPS matches and evidence decisions outside the plugin before rerunning the analysis. Review historical decisions before applying them to new data.

## Data conventions
Original file names, column keys, administrative identifiers and source values are retained for compatibility. In these identifiers, desa means village, kecamatan means district, kabupaten means regency and provinsi means province. Kode_BIG is the BIG code. Bukti means evidence, Alasan means rationale and Wilayah means region. Status_lama and Status_baru are the previous and revised categories.

## Research workflow
The two Processing algorithms and the Vector viewer cover ten stages. NCAI produces the geographic inventory. The second algorithm checks exclusions and estuary flags, aggregates reviewed BPS classifications, checks PPKT point counts by provincial code, links source IDs, applies confirmed ReCZ decisions, builds a matrix, compares regions and co-occurrence, runs five sensitivity scenarios and generates an HTML report. The viewer maps evidence. No network access is required.

The reviewed folder requires UTF-8 comma-separated files with the original column names. Preserve codes as text. The input contract is specific to the archived study.
- NCPEM_Skor_Bukti_Nasional_v2_2.csv contains the baseline matrix, ordinal codes, village totals and settlement bounds.
- NCPEM_National_Village_Audit_v2_1.csv contains KDEPUM, KDPPUM, BPS_class_final and geo_audit. Optional inventory verification compares every original field for direct_100m=1.
- PPKT_111_Titik_Audit.csv contains unique fid and Kode_BIG. Counts use existing administrative assignments.
- ReCZ_Evidence_Register.csv contains ID_bukti and Kode_BIG with supporting records.
- ReCZ_Audit_38_Provinsi.csv contains Kode_BIG, Status_lama, Status_baru, PPKT_total, Bukti_ID and Alasan.

The researcher supplies the four unchanged profiles and earlier ReCZ decisions. The tool checks consistency and applies supplied changes. Source appraisal, raw BPS matching and independent validation remain manual. Scenario E excludes historical upgrades linked to R13 and R14 in this register. Keep these identifiers stable. A and B use SE+ME and SE. C and D apply the respective thresholds with BPS coverage of at least 90 percent. Only applicable pairs enter summaries. Output schema differs from the historical master. Source hashes and category counts appear in manifest.json.

## Matrix viewer
Maintainer Kiky Permana Setiawan <kikypermana@umbjm.ac.id>. Code, icon and synthetic example licensed GPL-2.0-or-later. See LICENSE. No additional libraries, external services or telemetry.

## Quick start
1. Install the plugin ZIP via Plugins → Manage and Install Plugins → Install from ZIP. Enable experimental plugins if necessary. Open Vector → NCPEM or the toolbar icon.
2. The initial three rows are fictional. Open a UTF-8 comma-separated CSV following demo.csv. The NCPEM v2.3 research CSV can be loaded separately. Research data are excluded from this distribution.
3. Select a profile and status to filter provinces. Search by name or code. The support selector changes counts across all five profiles for the visible provinces. Multi-profile means two or more supported profiles. NA rows contribute zero applicable pairs.
4. Select a polygon layer and the field containing one- or two-digit province codes. Map visible rows copies all matching polygon features into a temporary layer with the selected profile status. Source geometry and attributes are preserved. Codes are padded to two digits. Missing and invalid codes are skipped. Check the match count and save the layer via Export → Save Features As.
5. Export visible CSV writes the seven assessment columns, excluding ancillary source fields. Treat province polygons as reporting units. Evidence strength does not measure area, dominance or policy performance.

## Input
Unique Kode_BIG and nonempty Provinsi plus MCZ_status (metropolitan), RCZ_status (rural), SICZ_status (small island), HTCZ_status (hinterland transition) and ReCZ_status (remote). Each cell accepts SE (strong), ME (moderate), IE (indicative), NE (evidence not established), or NA (outside scope across all five profiles). A researcher assigns the categories before import.
