# Text model results (v2, retrained)

Data: "Sentiment Analysis for Mental Health" (Combined_Data.csv), 4 classes used by the website
(Normal, Anxiety, Depression, Suicidal). After removing empty, duplicate and conflicting texts:
45,368 statements, split 80/10/10 (train 36,294 / validation 4,537 / test 4,537), stratified, seed 42.
Text-length features were removed (in this dataset Normal posts are very short, which lets a model cheat).

## Models compared (test set)
| Model | Accuracy | Macro-F1 | Suicidal recall |
|---|---|---|---|
| Complement Naive Bayes | 0.740 | 0.732 | 0.630 |
| Logistic Regression (C=10) | 0.816 | 0.815 | 0.691 |
| **Logistic Regression (C=3) - selected** | **0.817** | **0.815** | **0.710** |
| Linear SVM | 0.814 | 0.813 | 0.691 |
| XGBoost (20k features) | 0.820 | 0.816 | 0.689 |

Selected by validation macro-F1 among models that give probabilities. XGBoost is about equal but took 433 s to train vs 12 s.

## Old FYP 1 model vs new model (same test set)
| | Accuracy | Macro-F1 | Suicidal recall |
|---|---|---|---|
| FYP 1 model (197 training rows) | 0.602 | 0.561 | 0.431 |
| New model (36,294 training rows) | 0.817 | 0.815 | 0.710 |

## New model, per class (test set)
| Class | Precision | Recall | F1 |
|---|---|---|---|
| Normal | 0.924 | 0.956 | 0.940 |
| Anxiety | 0.827 | 0.912 | 0.867 |
| Depression | 0.786 | 0.723 | 0.753 |
| Suicidal | 0.691 | 0.710 | 0.701 |

Main confusion: Depression and Suicidal are often mixed up (322 Depression posts predicted Suicidal, 247 Suicidal posts predicted Depression). Their language overlaps heavily.

## By text length (test set)
| Length | n | Accuracy | Suicidal recall |
|---|---|---|---|
| 1-7 words | 642 | 0.963* | 0.545 |
| 8-19 words | 853 | 0.897* | 0.591 |
| 20-59 words | 926 | 0.757 | 0.718 |
| 60+ words | 2,116 | 0.768 | 0.726 |
*High accuracy on short text is mostly because short posts in this dataset are almost all Normal. Suicidal recall is the honest signal: it is weaker on short text, which is why the site asks for at least 8 words and adds a keyword safety check.

## Crisis threshold (flag when P(Suicidal) >= t)
| t | Suicidal recall | False alarms on other classes |
|---|---|---|
| 0.20 | 0.911 | 0.223 |
| 0.30 (used) | 0.842 | 0.164 |
| 0.40 | 0.768 | 0.120 |
| 0.50 | 0.684 | 0.084 |
A lower threshold catches more people at risk but raises false alarms. 0.30 was kept as a safety-first compromise.

## Limitations
- Data are English Reddit posts, not Malaysian student writing (including Malay or mixed language). Real-world accuracy on students is unknown; test on a small counselor-labelled student set.
- Labels in the public dataset are not clinically verified.
- The model is a screening aid, not a diagnosis. Bipolar, Stress and Personality disorder classes in the dataset were left out.
