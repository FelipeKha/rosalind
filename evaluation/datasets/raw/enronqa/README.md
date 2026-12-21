---
dataset_info:
  features:
  - name: email
    dtype: string
  - name: questions
    sequence: string
  - name: rephrased_questions
    sequence: string
  - name: gold_answers
    sequence: string
  - name: alternate_answers
    sequence:
      sequence: string
  - name: incorrect_answers
    sequence:
      sequence: string
  - name: path
    dtype: string
  - name: user
    dtype: string
  - name: questions_count
    dtype: int64
  - name: gold_rationales
    sequence: string
  - name: alternate_rationales
    sequence:
      sequence: string
  - name: include_email
    sequence: int64
  splits:
  - name: train
    num_bytes: 730246275
    num_examples: 73772
  - name: dev
    num_bytes: 347395653
    num_examples: 73772
  - name: test
    num_bytes: 319859974
    num_examples: 73772
  download_size: 666346042
  dataset_size: 1397501902
configs:
- config_name: default
  data_files:
  - split: train
    path: data/train-*
  - split: dev
    path: data/dev-*
  - split: test
    path: data/test-*
---
