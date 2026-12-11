from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("restaurant", "0001_initial")]

    # MATCH SIMPLE permits a shared line (no guest) or a draft (no batch).
    # The remaining foreign keys use Django's PostgreSQL deferrable default too.
    operations = [
        migrations.RunSQL(
            "ALTER TABLE order_line ADD CONSTRAINT order_line_guest_fk "
            "FOREIGN KEY (order_id, guest_no) REFERENCES order_guest (order_id, guest_no) "
            "MATCH SIMPLE DEFERRABLE INITIALLY DEFERRED",
            "ALTER TABLE order_line DROP CONSTRAINT order_line_guest_fk",
        ),
        migrations.RunSQL(
            "ALTER TABLE order_line ADD CONSTRAINT order_line_batch_fk "
            "FOREIGN KEY (order_id, batch_no) REFERENCES kitchen_batch (order_id, batch_no) "
            "MATCH SIMPLE DEFERRABLE INITIALLY DEFERRED",
            "ALTER TABLE order_line DROP CONSTRAINT order_line_batch_fk",
        ),
        migrations.RunSQL(
            "ALTER TABLE line_modifier ADD CONSTRAINT line_modifier_line_fk "
            "FOREIGN KEY (order_id, line_no) REFERENCES order_line (order_id, line_no) "
            "DEFERRABLE INITIALLY DEFERRED",
            "ALTER TABLE line_modifier DROP CONSTRAINT line_modifier_line_fk",
        ),
    ]
