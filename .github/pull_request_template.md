## Summary

<!-- What does this change and why? -->

## Validation

- [ ] `python manage.py test core --settings=renais_gin.test_settings` passes
- [ ] `python manage.py check --settings=renais_gin.test_settings` passes
- [ ] `python manage.py makemigrations --check --dry-run --settings=renais_gin.test_settings` is clean (or migrations included)
- [ ] `ruff check renais_gin/` passes
- [ ] No secrets, credentials, or real user data added
- [ ] Product claims stay honest (no implied verification, payments, or endorsement)

## Notes

<!-- Anything reviewers should know: migrations, settings, deployment impact. -->
