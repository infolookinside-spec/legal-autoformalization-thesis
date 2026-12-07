# SIC candidate comparison (RGSA v5.0.12.2)
Run with Python 3.10+ (standard library):

    python sic.py --metrics full_task_metrics.csv --corpus rgsa_formalization_inputs_v5122_human_approved.zip

Inputs are included. NDC and TTL are previously computed candidate measurements from the full-task analysis. The script recomputes all three SIC variants and verifies adaptation counts and unique adaptation-to-source links directly against the public corpus. SIC1=NDC+NAC; SIC2=NDC+NAC+SNC; SIC3=NDC+ADC+SNC. Pearson r and Spearman rho (average ranks for ties) are calculated relative to TTL. R2 is Pearson r squared (simple OLS with intercept). Quartiles use linear interpolation, SD is sample standard deviation. Groups follow existing split labels. Source IDs denote legislative anchors, not necessarily distinct modification targets; ADC is not a validated count of modification operations. No semantic ground truth or formalization outcomes are used. No corpus modifications.
