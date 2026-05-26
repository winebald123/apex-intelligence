# APEX Intelligence

**Production-Ready Financial Insights Platform for Mauritian SMEs**

AI-powered financial analytics with universal CSV processing, automated categorization, and predictive forecasting.

## Quick Start

```
# Install dependencies
pip install -r requirements.txt

# Run application
python app.py
```

Open **http://localhost:5000**

## Features

### Universal CSV Parser
- Auto-detects column formats
- Handles any date format
- Works with debit/credit or single amount
- Multiple encodings (UTF-8, Latin-1, etc.)
- Robust error handling

### AI Categorization
- Sales, Services, Investment, Refunds (income)
- Rent, Utilities, Salaries, Marketing, etc. (expenses)
- Confidence scoring
- Learns from patterns

### Analytics
- Monthly cash flow trends
- Category breakdown
- Income vs expense charts
- Custom date ranges

### Forecasting
- 3, 6, or 12-month predictions
- Confidence scores
- Trend analysis

## Security

- Password hashing (PBKDF2-SHA256)
- Session-based authentication
- Data isolation per user
- SQL injection protection
- XSS protection

## Author

[Winebald Banituze](https://github.com/banituze)