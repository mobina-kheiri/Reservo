from django.db import migrations, models


def truncate_prices(apps, schema_editor):
    service = apps.get_model("businesses", "Service")
    service.objects.using(schema_editor.connection.alias).update(
        price=models.Func(models.F("price"), function="TRUNC")
    )


class Migration(migrations.Migration):
    dependencies = [
        ("businesses", "0006_alter_businessprofile_options_alter_category_options_and_more"),
    ]

    operations = [
        # Truncate explicitly: PostgreSQL's numeric-to-integer cast can round.
        # Reversing restores the decimal column, but cannot restore lost fractions.
        migrations.RunPython(truncate_prices, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="service",
            name="price",
            field=models.IntegerField(help_text="Price in whole toman."),
        ),
    ]
