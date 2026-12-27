import os
import csv
from pathlib import Path
from django.core.management.base import BaseCommand
from django.core.files import File
from django.conf import settings

from manuals.models import Machine, Document, RevisionLabel, IndexStatus
from manuals.services.indexing_service import index_document

REQUIRED_COLUMNS = {'machine_id', 'model', 'machine_name', 'document_id', 'revision', 'pdf_filename'}

class Command(BaseCommand):
    help = "Seeds machines from machine_manual_index.csv and indexes the 3 official equipment manuals from Manuals/."

    def add_arguments(self, parser):
        parser.add_argument('--csv', type=str, help='Custom path to machine_manual_index.csv')
        parser.add_argument('--manuals', type=str, help='Custom path to Manuals directory')
        parser.add_argument('--force-reindex', action='store_true', help='Force re-indexing if already indexed')

    def handle(self, *args, **options):
        base_dir = settings.BASE_DIR

        # Locate CSV
        csv_path = None
        candidate_csvs = [
            options.get('csv'),
            base_dir / 'machine_manual_index.csv',
            Path(r"C:\Users\bhuva\Downloads\Round 1 Student Pack\machine_manual_index.csv"),
        ]
        for c in candidate_csvs:
            if c and Path(c).is_file():
                csv_path = Path(c)
                break

        if not csv_path:
            self.stdout.write(self.style.ERROR(
                f"Error: machine_manual_index.csv not found! Checked locations:\n" +
                "\n".join([f" - {p}" for p in candidate_csvs if p])
            ))
            return

        # Locate Manuals folder
        manuals_dir = None
        candidate_dirs = [
            options.get('manuals'),
            base_dir / 'seed_manuals',
            base_dir / 'Manuals',
            Path(r"C:\Users\bhuva\Downloads\Round 1 Student Pack\Manuals"),
        ]
        for d in candidate_dirs:
            if d and Path(d).is_dir():
                manuals_dir = Path(d)
                break

        if not manuals_dir:
            self.stdout.write(self.style.ERROR(
                f"Error: Manuals directory not found! Checked locations:\n" +
                "\n".join([f" - {d}" for d in candidate_dirs if d])
            ))
            return

        self.stdout.write(self.style.MIGRATE_HEADING(f"Using metadata CSV: {csv_path}"))
        self.stdout.write(self.style.MIGRATE_HEADING(f"Using Manuals folder: {manuals_dir}"))

        # Read CSV with DictReader
        records = []
        with open(csv_path, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            headers = [h.strip() for h in (reader.fieldnames or [])]
            missing_cols = REQUIRED_COLUMNS - set(headers)
            if missing_cols:
                self.stdout.write(self.style.ERROR(
                    f"Error: CSV is missing required columns: {sorted(list(missing_cols))}.\n"
                    f"Actual headers found in CSV: {headers}"
                ))
                return

            for row in reader:
                clean_row = {k.strip(): (v.strip() if v else "") for k, v in row.items()}
                records.append(clean_row)

        self.stdout.write(f"Read {len(records)} records from index file.")

        summary_rows = []
        force_reindex = options.get('force_reindex', False)

        for rec in records:
            m_id = rec['machine_id']
            m_model = rec['model']
            m_name = rec['machine_name']
            doc_id = rec['document_id']
            rev = rec['revision']
            pdf_filename = rec['pdf_filename']

            # Step 1: Register or retrieve Machine
            machine, _ = Machine.objects.get_or_create(
                machine_id=m_id,
                defaults={'name': m_name, 'description': f"Model {m_model}"}
            )
            # Update name if empty
            if not machine.name:
                machine.name = m_name
                machine.save(update_fields=['name'])

            # Step 2: Check PDF file
            pdf_path = manuals_dir / pdf_filename
            if not pdf_path.exists():
                self.stdout.write(self.style.ERROR(f"File not found: {pdf_path}"))
                summary_rows.append((doc_id, rev, 0, 0, "FILE_MISSING"))
                continue

            # Step 3: Register or update Document (Idempotent)
            doc = Document.objects.filter(document_id=doc_id).first()
            already_indexed = (doc and doc.index_status == IndexStatus.INDEXED and not force_reindex)

            if not doc:
                doc = Document(
                    document_id=doc_id,
                    machine=machine,
                    title=f"{m_name} ({m_model}) Manual",
                    model=m_model,
                    revision=rev,
                    revision_label=RevisionLabel.UNSPECIFIED
                )
                with open(pdf_path, 'rb') as f:
                    doc.file.save(pdf_filename, File(f), save=True)
            elif force_reindex:
                # Update file if forced
                with open(pdf_path, 'rb') as f:
                    doc.file.save(pdf_filename, File(f), save=False)
                doc.revision = rev
                doc.model = m_model
                doc.save()

            # Step 4: Index if not already indexed
            if not already_indexed:
                self.stdout.write(f"Indexing {doc.document_id} ({pdf_filename})...")
                try:
                    index_document(doc, reindex=force_reindex)
                    summary_rows.append((doc.document_id, doc.revision, doc.page_count, doc.passage_count, "INDEXED"))
                except Exception as e:
                    summary_rows.append((doc.document_id, doc.revision, 0, 0, f"FAILED: {e}"))
            else:
                summary_rows.append((doc.document_id, doc.revision, doc.page_count, doc.passage_count, "ALREADY_INDEXED"))

        # Print formatted summary table
        self.stdout.write("\n" + "=" * 80)
        self.stdout.write(f"{'DOCUMENT ID':<18} | {'REVISION':<10} | {'PAGES':<7} | {'PASSAGES':<10} | {'STATUS'}")
        self.stdout.write("-" * 80)
        for r in summary_rows:
            self.stdout.write(f"{r[0]:<18} | {r[1]:<10} | {r[2]:<7} | {r[3]:<10} | {r[4]}")
        self.stdout.write("=" * 80 + "\n")
        self.stdout.write(self.style.SUCCESS("seed_manuals execution completed successfully!"))
