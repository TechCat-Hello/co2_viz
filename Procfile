release: python manage.py migrate && python manage.py createcachetable
web: gunicorn weatherco2project.wsgi:application
