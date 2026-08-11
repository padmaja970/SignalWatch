# GitHub setup

Configure the repository and push the `main` branch:

```powershell
git remote add origin https://github.com/rajashekar7339/SignalWatch.git
git branch -M main
git push -u origin main
```

When Git prompts for credentials, use your GitHub username and a GitHub
personal access token as the password. Never commit a token or place it in a
remote URL. If a token is exposed, revoke it and create a replacement.
