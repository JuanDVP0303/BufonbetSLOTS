"""
Trigger de PostgreSQL que hace la tabla de auditoría append-only: rechaza UPDATE y
DELETE de cualquier origen (ORM, admin, SQL directo). Solo PostgreSQL; en otros motores
no hace nada.

No cubre TRUNCATE (lo usa el vaciado de la BD de tests): en producción el rol de la
aplicación no debe tener privilegio TRUNCATE sobre la tabla (docs/DEPLOYMENT.md §10).
Un superusuario o el dueño de la tabla pueden desactivar el trigger: para eso está la
verificación de la cadena (verify_audit_chain) y el anclaje externo del hash de cabeza.
"""
from django.db import migrations

CREATE = """
CREATE OR REPLACE FUNCTION audit_spin_log_reject_change() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION USING
        MESSAGE = 'audit_spin_log es inmutable: ' || TG_OP || ' no permitido',
        ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_spin_log_immutable ON audit_spin_log;
CREATE TRIGGER audit_spin_log_immutable
    BEFORE UPDATE OR DELETE ON audit_spin_log
    FOR EACH ROW EXECUTE FUNCTION audit_spin_log_reject_change();
"""

DROP = """
DROP TRIGGER IF EXISTS audit_spin_log_immutable ON audit_spin_log;
DROP FUNCTION IF EXISTS audit_spin_log_reject_change();
"""


def _run(sql):
    def apply(apps, schema_editor):
        if schema_editor.connection.vendor == "postgresql":
            schema_editor.execute(sql)
    return apply


class Migration(migrations.Migration):

    dependencies = [
        ("app_audit", "0002_spinauditlog_player_user_id_and_more"),
    ]

    operations = [
        migrations.RunPython(_run(CREATE), _run(DROP)),
    ]
