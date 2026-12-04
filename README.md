# Our Little Circle

A Django app for planning outings with friends. The project lives in [`my_little_circle/`](my_little_circle/). See [`my_little_circle/README.md`](my_little_circle/README.md) for features and setup.

```powershell
git clone <this-repo> myworld
cd myworld\my_little_circle
python -m venv .venv; .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
python manage.py migrate
python manage.py runserver
```
