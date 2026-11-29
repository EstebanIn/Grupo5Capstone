import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("colegio", "0026_fuentebiblioteca_propuestas"),
    ]

    operations = [
        migrations.CreateModel(
            name="ConfiguracionIA",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("proveedor", models.CharField(blank=True, choices=[("gemini", "Gemini"), ("qwen", "Qwen")],
                                               help_text="Vacío: el proveedor predeterminado del servidor.",
                                               max_length=20)),
                ("conexiones", models.TextField(blank=True)),
                ("actualizado", models.DateTimeField(auto_now=True)),
                ("actualizado_por", models.ForeignKey(blank=True, null=True,
                                                      on_delete=django.db.models.deletion.SET_NULL,
                                                      related_name="+", to=settings.AUTH_USER_MODEL)),
                ("institucion", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                                     related_name="configuracion_ia", to="colegio.institucion")),
            ],
            options={
                "verbose_name": "configuración de IA",
                "verbose_name_plural": "configuraciones de IA",
            },
        ),
    ]
