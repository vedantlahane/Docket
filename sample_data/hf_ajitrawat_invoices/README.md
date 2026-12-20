# Hugging Face Invoice Sample Dataset (`AjitRawat/invoice`)

- **Source**: https://huggingface.co/datasets/AjitRawat/invoice
- **Snapshot SHA**: `2e51a766007d373c6fbbe0ce2c6d5f832de538e2`
- **Split**: `train` (22 invoices, 3.73 MB of images)
- **License note**: No explicit license tag is declared in the upstream dataset README/cardData. Treat as local development/evaluation data until upstream licensing is verified.

## Files
- `invoice_00.*` .. `invoice_21.*`: Invoice images downloaded from the Hugging Face Datasets Server.
- `ground_truth.jsonl`: Full parsed `ground_truth` payload (`gt_parse.header` + `gt_parse.items`) keyed by `filename`.
- `answer_key.csv`: Flattened header summary (`invoice_date`, `amount`, `gstin_no`, `pan`, `order_no`, `customer_no`, `items_count`, `address`) for quick inspection and OCR benchmarking.
