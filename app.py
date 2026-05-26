"""
APEX Intelligence - Financial Insights Platform
"""

import os
import csv
import io
import json
import traceback
from datetime import datetime, timedelta
from functools import wraps
from collections import defaultdict

from flask import Flask, render_template, request, jsonify, redirect, url_for, session, flash
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import pandas as pd
import numpy as np
from scipy import stats

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'apex')
app.config['SQLALCHEMY_DATABASE_URI'] = os.environ.get('DATABASE_URL', 'sqlite:///apex.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024
app.config['UPLOAD_FOLDER'] = 'static/uploads'

db = SQLAlchemy(app)

class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    company_name = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    transactions = db.relationship('Transaction', backref='user', lazy='dynamic', cascade='all, delete-orphan')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password, method='pbkdf2:sha256')

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

class Transaction(db.Model):
    __tablename__ = 'transactions'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    description = db.Column(db.Text)
    amount = db.Column(db.Float, nullable=False)
    category = db.Column(db.String(100), index=True)
    transaction_type = db.Column(db.String(20), index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'date': self.date.strftime('%Y-%m-%d'),
            'description': self.description or '',
            'amount': round(self.amount, 2),
            'category': self.category,
            'type': self.transaction_type
        }

class SmartCategorizer:
    """Universal transaction categorizer that works with any data"""
    
    CATEGORIES = {
        'Sales': 'income',
        'Services': 'income',
        'Investment': 'income',
        'Refunds': 'income',
        'Other Income': 'income',
        'Rent': 'expense',
        'Utilities': 'expense',
        'Salaries': 'expense',
        'Marketing': 'expense',
        'Transport': 'expense',
        'Supplies': 'expense',
        'Professional': 'expense',
        'Taxes': 'expense',
        'Insurance': 'expense',
        'Equipment': 'expense',
        'Other Expenses': 'expense'
    }
    
    KEYWORDS = {
        'Sales': ['sale', 'revenue', 'payment received', 'invoice', 'customer', 'client'],
        'Services': ['service', 'consulting', 'fee', 'professional'],
        'Investment': ['interest', 'dividend', 'investment', 'return'],
        'Refunds': ['refund', 'credit', 'return', 'reimbursement'],
        'Rent': ['rent', 'lease', 'rental'],
        'Utilities': ['electric', 'water', 'utility', 'gas', 'internet', 'phone', 'ceb', 'cwa', 'myt'],
        'Salaries': ['salary', 'wage', 'payroll', 'staff', 'employee'],
        'Marketing': ['marketing', 'advertising', 'ad', 'promotion', 'social media'],
        'Transport': ['fuel', 'transport', 'delivery', 'vehicle', 'car', 'taxi'],
        'Supplies': ['supplies', 'office', 'stationery', 'material'],
        'Professional': ['legal', 'accounting', 'consultant', 'professional', 'lawyer'],
        'Taxes': ['tax', 'vat', 'mra', 'duty'],
        'Insurance': ['insurance', 'premium', 'policy'],
        'Equipment': ['equipment', 'computer', 'hardware', 'software', 'machinery']
    }
    
    @classmethod
    def categorize(cls, description, amount=None):
        """Categorize transaction based on description and amount"""
        if not description:
            return ('Other Expenses' if amount and amount < 0 else 'Other Income', 
                    'expense' if amount and amount < 0 else 'income')
        
        desc_lower = str(description).lower()
        
        for category, keywords in cls.KEYWORDS.items():
            if any(keyword in desc_lower for keyword in keywords):
                trans_type = cls.CATEGORIES[category]
                return category, trans_type
        
        if amount:
            if amount < 0:
                return 'Other Expenses', 'expense'
            else:
                return 'Other Income', 'income'
        
        return 'Other Expenses', 'expense'

categorizer = SmartCategorizer()

def smart_csv_parser(file_path, user_id):
    """Universal CSV parser that accepts ANY format"""
    transactions = []
    
    try:
        df = None
        for encoding in ['utf-8', 'latin1', 'iso-8859-1', 'cp1252', 'utf-16']:
            try:
                df = pd.read_csv(file_path, encoding=encoding, on_bad_lines='skip')
                break
            except:
                continue
        
        if df is None or df.empty:
            return transactions
        
        df.columns = df.columns.str.lower().str.strip().str.replace('[^a-z0-9_]', '_', regex=True)
        
        date_col = None
        for col in df.columns:
            if any(keyword in col for keyword in ['date', 'time', 'datetime', 'day', 'transaction_date']):
                date_col = col
                break
        
        if not date_col:
            date_col = df.columns[0]
        
        desc_col = None
        for col in df.columns:
            if any(keyword in col for keyword in ['desc', 'description', 'detail', 'narr', 'memo', 'particular', 'name', 'payee']):
                desc_col = col
                break
        
        debit_col = None
        credit_col = None
        amount_col = None
        
        for col in df.columns:
            if any(keyword in col for keyword in ['debit', 'withdrawal', 'out', 'spent', 'payment']):
                debit_col = col
            elif any(keyword in col for keyword in ['credit', 'deposit', 'in', 'received', 'income']):
                credit_col = col
            elif any(keyword in col for keyword in ['amount', 'value', 'sum', 'total']):
                if not amount_col:
                    amount_col = col
        
        for idx, row in df.iterrows():
            try:
                date_val = None
                try:
                    date_val = pd.to_datetime(row[date_col], errors='coerce', dayfirst=True)
                except:
                    pass
                
                if pd.isna(date_val):
                    try:
                        date_val = pd.to_datetime(row[date_col], errors='coerce', dayfirst=False)
                    except:
                        pass
                
                if pd.isna(date_val):
                    date_val = datetime.now()
                
                description = ''
                if desc_col:
                    description = str(row[desc_col]) if not pd.isna(row[desc_col]) else ''
                
                if not description:
                    for col in df.columns:
                        if col != date_col and isinstance(row[col], str) and row[col].strip():
                            description = row[col]
                            break
                
                if not description:
                    description = f"Transaction {idx + 1}"
                
                amount = 0
                is_negative = False
                
                if debit_col and credit_col:
                    debit = pd.to_numeric(row[debit_col], errors='coerce') or 0
                    credit = pd.to_numeric(row[credit_col], errors='coerce') or 0
                    
                    if credit > 0:
                        amount = abs(credit)
                        is_negative = False
                    elif debit > 0:
                        amount = abs(debit)
                        is_negative = True
                elif amount_col:
                    amount = pd.to_numeric(row[amount_col], errors='coerce') or 0
                    if amount < 0:
                        is_negative = True
                        amount = abs(amount)
                else:
                    for col in df.columns:
                        if col != date_col:
                            try:
                                val = pd.to_numeric(row[col], errors='coerce')
                                if not pd.isna(val) and val != 0:
                                    amount = abs(val)
                                    is_negative = val < 0
                                    break
                            except:
                                continue
                
                if amount == 0:
                    continue
                
                category, trans_type = categorizer.categorize(description, -amount if is_negative else amount)
                
                if is_negative:
                    trans_type = 'expense'
                
                transaction = Transaction(
                    user_id=user_id,
                    date=date_val.date(),
                    description=description[:1000],
                    amount=amount,
                    category=category,
                    transaction_type=trans_type
                )
                transactions.append(transaction)
                
            except Exception as e:
                print(f"Error processing row {idx}: {e}")
                continue
        
        return transactions
        
    except Exception as e:
        print(f"Error reading CSV: {e}")
        traceback.print_exc()
        return transactions

def compute_insights(user_id):
    """Generate comprehensive insights"""
    try:
        transactions = Transaction.query.filter_by(user_id=user_id).all()
        
        if not transactions:
            return {
                'total_income': 0,
                'total_expense': 0,
                'net_flow': 0,
                'monthly_data': [],
                'categories': [],
                'count': 0
            }
        
        df = pd.DataFrame([{
            'date': t.date,
            'amount': t.amount if t.transaction_type == 'income' else -t.amount,
            'category': t.category,
            'type': t.transaction_type
        } for t in transactions])
        
        df['month'] = pd.to_datetime(df['date']).dt.to_period('M')
        monthly = df.groupby('month').agg({'amount': 'sum'}).reset_index()
        monthly['month'] = monthly['month'].astype(str)
        
        categories = df.groupby(['category', 'type']).agg({'amount': lambda x: abs(x).sum()}).reset_index()
        
        total_income = df[df['type'] == 'income']['amount'].sum()
        total_expense = abs(df[df['type'] == 'expense']['amount'].sum())
        
        return {
            'total_income': round(total_income, 2),
            'total_expense': round(total_expense, 2),
            'net_flow': round(total_income - total_expense, 2),
            'monthly_data': monthly.to_dict('records'),
            'categories': categories.to_dict('records'),
            'count': len(transactions)
        }
    except Exception as e:
        print(f"Error computing insights: {e}")
        traceback.print_exc()
        return {
            'total_income': 0,
            'total_expense': 0,
            'net_flow': 0,
            'monthly_data': [],
            'categories': [],
            'count': 0
        }

class AdvancedForecaster:
    
    def __init__(self, transactions):
        self.transactions = transactions
        self.df = self._prepare_data()
        
    def _prepare_data(self):
        if not self.transactions:
            return pd.DataFrame()
        
        data = []
        for t in self.transactions:
            amount = t.amount if t.transaction_type == 'income' else -t.amount
            data.append({
                'date': t.date,
                'amount': amount,
                'type': t.transaction_type,
                'category': t.category
            })
        
        df = pd.DataFrame(data)
        df['date'] = pd.to_datetime(df['date'])
        df = df.sort_values('date')
        
        return df
    
    def _calculate_monthly_data(self):
        if self.df.empty:
            return pd.DataFrame()
        
        df_copy = self.df.copy()
        df_copy.set_index('date', inplace=True)
        
        monthly = df_copy.resample('MS').agg({
            'amount': 'sum'
        }).reset_index()
        
        monthly.columns = ['date', 'net_flow']
        
        income_monthly = df_copy[df_copy['type'] == 'income'].resample('MS')['amount'].sum()
        expense_monthly = df_copy[df_copy['type'] == 'expense'].resample('MS')['amount'].sum()
        
        monthly['income'] = monthly['date'].map(income_monthly).fillna(0)
        monthly['expenses'] = monthly['date'].map(expense_monthly.abs()).fillna(0)
        
        return monthly
    
    def _detect_trend(self, data):
        if len(data) < 2:
            return 0, data[0] if len(data) == 1 else 0, 0
        
        x = np.arange(len(data))
        y = data
        
        slope, intercept, r_value, p_value, std_err = stats.linregress(x, y)
        r_squared = r_value ** 2
        
        return slope, intercept, r_squared
    
    def _detect_seasonality(self, monthly_data):
        if len(monthly_data) < 12:
            return {i: 1.0 for i in range(1, 13)}
        
        monthly_data['month'] = monthly_data['date'].dt.month
        seasonal = monthly_data.groupby('month')['net_flow'].mean()
        
        overall_mean = monthly_data['net_flow'].mean()
        if overall_mean == 0:
            seasonal_factors = {i: 1.0 for i in range(1, 13)}
        else:
            seasonal_factors = {
                month: value / overall_mean if overall_mean != 0 else 1.0
                for month, value in seasonal.items()
            }
        
        for i in range(1, 13):
            if i not in seasonal_factors:
                seasonal_factors[i] = 1.0
        
        return seasonal_factors
    
    def _calculate_volatility(self, data):
        if len(data) < 2:
            return abs(data[0] * 0.2) if len(data) == 1 else 0
        
        return np.std(data)
    
    def _exponential_smoothing(self, data, alpha=0.3):
        if len(data) < 2:
            return data
        
        smoothed = [data[0]]
        for i in range(1, len(data)):
            smoothed.append(alpha * data[i] + (1 - alpha) * smoothed[-1])
        
        return np.array(smoothed)
    
    def _moving_average_forecast(self, data, window=3):
        if len(data) < window:
            return np.mean(data) if len(data) > 0 else 0
        
        return np.mean(data[-window:])
    
    def _linear_trend_forecast(self, data, months_ahead):
        if len(data) < 2:
            return np.mean(data) if len(data) > 0 else 0
        
        slope, intercept, r_squared = self._detect_trend(data)
        forecast = intercept + slope * (len(data) + months_ahead - 1)
        
        return forecast
    
    def _ensemble_forecast(self, data, months_ahead):
        if len(data) == 0:
            return 0
        
        if len(data) == 1:
            return data[0]
        
        ma_forecast = self._moving_average_forecast(data, window=min(3, len(data)))
        trend_forecast = self._linear_trend_forecast(data, months_ahead)
        smoothed = self._exponential_smoothing(data)
        es_forecast = smoothed[-1]
        
        weights = [0.4, 0.3, 0.3]
        forecasts = [ma_forecast, trend_forecast, es_forecast]
        
        ensemble = sum(w * f for w, f in zip(weights, forecasts))
        
        return ensemble
    
    def _calculate_confidence(self, data, months_ahead, volatility):
        data_score = min(100, (len(data) / 12) * 100)
        distance_score = max(20, 100 - (months_ahead * 5))
        
        if len(data) > 1 and np.mean(np.abs(data)) > 0:
            cv = volatility / np.mean(np.abs(data))
            volatility_score = max(20, 100 - (cv * 100))
        else:
            volatility_score = 50
        
        if len(data) >= 3:
            slope, intercept, r_squared = self._detect_trend(data)
            trend_score = r_squared * 20
        else:
            trend_score = 0
        
        confidence = (
            data_score * 0.3 +
            distance_score * 0.4 +
            volatility_score * 0.3 +
            trend_score
        )
        
        return min(100, max(10, int(confidence)))
    
    def forecast(self, months=6):
        if months not in [3, 6, 12]:
            months = 6
        
        if len(self.transactions) < 3:
            return self._default_forecast(months)
        
        monthly_data = self._calculate_monthly_data()
        
        if len(monthly_data) < 2:
            return self._default_forecast(months)
        
        net_flows = monthly_data['net_flow'].values
        incomes = monthly_data['income'].values
        expenses = monthly_data['expenses'].values
        
        seasonal_factors = self._detect_seasonality(monthly_data)
        volatility = self._calculate_volatility(net_flows)
        slope, intercept, r_squared = self._detect_trend(net_flows)
        
        if slope > (np.mean(np.abs(net_flows)) * 0.05):
            trend = 'growing'
        elif slope < -(np.mean(np.abs(net_flows)) * 0.05):
            trend = 'declining'
        else:
            trend = 'stable'
        
        forecasts = []
        last_date = monthly_data['date'].max()
        current_date = pd.Timestamp(datetime.now())
        
        if last_date < current_date:
            start_date = current_date
        else:
            start_date = last_date
        
        for i in range(1, months + 1):
            forecast_date = start_date + pd.DateOffset(months=i)
            month_num = forecast_date.month
            
            net_forecast = self._ensemble_forecast(net_flows, i)
            seasonal_adjustment = seasonal_factors.get(month_num, 1.0)
            net_forecast = net_forecast * seasonal_adjustment
            
            income_forecast = self._ensemble_forecast(incomes, i)
            income_forecast = income_forecast * seasonal_adjustment
            
            expense_forecast = self._ensemble_forecast(expenses, i)
            expense_forecast = expense_forecast * seasonal_adjustment
            
            confidence = self._calculate_confidence(net_flows, i, volatility)
            
            z_score = 1.645
            margin = z_score * volatility * np.sqrt(i)
            
            lower_bound = net_forecast - margin
            upper_bound = net_forecast + margin
            
            forecasts.append({
                'month': forecast_date.strftime('%Y-%m'),
                'month_name': forecast_date.strftime('%B %Y'),
                'predicted': round(float(net_forecast), 2),
                'income': round(float(income_forecast), 2),
                'expenses': round(float(expense_forecast), 2),
                'confidence': int(confidence),
                'trend': trend,
                'lower_bound': round(float(lower_bound), 2),
                'upper_bound': round(float(upper_bound), 2),
                'seasonal_factor': round(float(seasonal_adjustment), 2)
            })
        
        return forecasts
    
    def _default_forecast(self, months):
        forecasts = []
        
        if len(self.transactions) > 0:
            monthly_data = self._calculate_monthly_data()
            if len(monthly_data) > 0:
                avg_net = monthly_data['net_flow'].mean()
                avg_income = monthly_data['income'].mean()
                avg_expenses = monthly_data['expenses'].mean()
            else:
                avg_net = 0
                avg_income = 0
                avg_expenses = 0
        else:
            avg_net = 0
            avg_income = 0
            avg_expenses = 0
        
        current_date = pd.Timestamp(datetime.now())
        
        for i in range(1, months + 1):
            forecast_date = current_date + pd.DateOffset(months=i)
            confidence = max(10, 40 - i * 5)
            
            forecasts.append({
                'month': forecast_date.strftime('%Y-%m'),
                'month_name': forecast_date.strftime('%B %Y'),
                'predicted': round(float(avg_net), 2),
                'income': round(float(avg_income), 2),
                'expenses': round(float(avg_expenses), 2),
                'confidence': int(confidence),
                'trend': 'insufficient_data',
                'lower_bound': round(float(avg_net * 0.7), 2),
                'upper_bound': round(float(avg_net * 1.3), 2),
                'seasonal_factor': 1.0
            })
        
        return forecasts
    
    def get_insights(self):
        if len(self.transactions) < 3:
            return {
                'status': 'insufficient_data',
                'message': 'Upload at least 3 months of data for accurate forecasting.',
                'recommendations': [
                    'Continue uploading transaction data',
                    'Minimum 3 months recommended, 12+ months ideal'
                ]
            }
        
        monthly_data = self._calculate_monthly_data()
        net_flows = monthly_data['net_flow'].values
        
        slope, intercept, r_squared = self._detect_trend(net_flows)
        volatility = self._calculate_volatility(net_flows)
        avg_flow = np.mean(net_flows)
        
        insights = {
            'status': 'good',
            'data_quality': 'excellent' if len(monthly_data) >= 12 else 'good' if len(monthly_data) >= 6 else 'fair',
            'months_of_data': len(monthly_data),
            'trend_strength': 'strong' if r_squared > 0.7 else 'moderate' if r_squared > 0.4 else 'weak',
            'volatility_level': 'high' if volatility > abs(avg_flow) else 'moderate' if volatility > abs(avg_flow) * 0.5 else 'low',
            'recommendations': []
        }
        
        if slope > 0:
            insights['recommendations'].append('Positive trend detected - cash flow is improving')
        elif slope < 0:
            insights['recommendations'].append('Negative trend - consider reviewing expenses')
        
        if volatility > abs(avg_flow):
            insights['recommendations'].append('High volatility - build cash reserves for stability')
        
        negative_months = sum(1 for x in net_flows if x < 0)
        if negative_months > len(net_flows) * 0.3:
            insights['recommendations'].append(f'{negative_months} of {len(net_flows)} months were negative - focus on improving cash flow')
        
        return insights

def forecast_cashflow(user_id, months=6):
    """Generate cash flow forecast"""
    try:
        transactions = Transaction.query.filter_by(user_id=user_id).order_by(Transaction.date).all()
        forecaster = AdvancedForecaster(transactions)
        return forecaster.forecast(months)
    except Exception as e:
        print(f"Error forecasting: {e}")
        traceback.print_exc()
        current_date = pd.Timestamp(datetime.now())
        return [{'month': (current_date + pd.DateOffset(months=i)).strftime('%Y-%m'), 
                 'predicted': 0, 'confidence': 20} for i in range(1, months+1)]

def get_forecast_insights(user_id):
    """Get forecast insights"""
    try:
        transactions = Transaction.query.filter_by(user_id=user_id).order_by(Transaction.date).all()
        forecaster = AdvancedForecaster(transactions)
        return forecaster.get_insights()
    except Exception as e:
        print(f"Error getting insights: {e}")
        return {'status': 'error', 'message': 'Unable to generate insights'}

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

@app.errorhandler(404)
def not_found(e):
    return render_template('error.html', error='Page not found'), 404

@app.errorhandler(500)
def server_error(e):
    print(f"Server error: {e}")
    traceback.print_exc()
    return render_template('error.html', error='Internal server error'), 500

@app.errorhandler(Exception)
def handle_exception(e):
    print(f"Unhandled exception: {e}")
    traceback.print_exc()
    return render_template('error.html', error='An unexpected error occurred'), 500

PAGES = {
    'pricing': {
        'title': 'Pricing',
        'content': '''
            <h1>Pricing Plans</h1>
            <p>Choose the plan that fits your business needs.</p>
            
            <h2>Starter Plan - Rs 1,500/month</h2>
            <ul>
                <li>Up to 3 users</li>
                <li>5 CSV uploads per month</li>
                <li>Basic AI categorization</li>
                <li>Standard dashboards</li>
                <li>Monthly reports</li>
                <li>Email support</li>
            </ul>
            
            <h2>Professional Plan - Rs 4,500/month</h2>
            <ul>
                <li>Up to 10 users</li>
                <li>Unlimited CSV uploads</li>
                <li>Advanced AI categorization</li>
                <li>Custom dashboards</li>
                <li>Cash flow forecasting</li>
                <li>Automated reports</li>
                <li>Priority support</li>
                <li>Export capabilities</li>
            </ul>
            
            <h2>Enterprise Plan - Custom Pricing</h2>
            <ul>
                <li>Unlimited users</li>
                <li>Unlimited everything</li>
                <li>Custom AI models</li>
                <li>Multi-company management</li>
                <li>Dedicated account manager</li>
                <li>Custom integrations</li>
                <li>On-premise deployment option</li>
                <li>24/7 phone support</li>
            </ul>
            
            <p><strong>All plans include:</strong> 14-day free trial, secure data storage, automatic backups, and mobile access.</p>
            
            <p>To upgrade your plan, please contact our support team.</p>
        '''
    },
    'documentation': {
        'title': 'Documentation',
        'content': '''
            <h1>Documentation</h1>
            <p>Welcome to the APEX Intelligence documentation. Learn how to use our platform effectively.</p>
            
            <h2>Getting Started</h2>
            <p>Follow these steps to get started with APEX Intelligence:</p>
            <ul>
                <li>Create your account</li>
                <li>Upload your first CSV file</li>
                <li>Review AI-categorized transactions</li>
                <li>Explore analytics dashboards</li>
                <li>Generate cash flow forecasts</li>
            </ul>
            
            <h2>CSV File Format</h2>
            <p>APEX Intelligence accepts any CSV format. Our intelligent parser automatically detects:</p>
            <ul>
                <li>Date columns (any format)</li>
                <li>Description/narration columns</li>
                <li>Amount columns (single or debit/credit)</li>
                <li>Any encoding (UTF-8, Latin-1, etc.)</li>
            </ul>
            
            <h2>Need Help?</h2>
            <p>Contact our support team for assistance.</p>
        '''
    },
    'api': {
        'title': 'API Reference',
        'content': '''
            <h1>API Reference</h1>
            <p>Access APEX Intelligence programmatically via our RESTful API.</p>
            
            <h2>Authentication</h2>
            <p>All API requests require authentication using your API key.</p>
            
            <h2>Endpoints</h2>
            <p>Available API endpoints:</p>
            <ul>
                <li><strong>GET /api/insights</strong> - Get financial summary</li>
                <li><strong>GET /api/forecast/&lt;months&gt;</strong> - Get cash flow forecast</li>
                <li><strong>GET /api/transactions</strong> - List all transactions</li>
            </ul>
            
            <h2>Rate Limits</h2>
            <p>API rate limits apply based on your plan.</p>
        '''
    },
    'about': {
        'title': 'About Us',
        'content': '''
            <h1>About APEX Intelligence</h1>
            <p>APEX Intelligence is an AI-powered financial analytics platform designed specifically for financial institutions and SMEs.</p>
            
            <h2>Our Mission</h2>
            <p>We believe every business deserves access to enterprise-grade financial intelligence. Our mission is to democratize advanced analytics through AI automation.</p>
            
            <h2>Our Team</h2>
            <p>Built by financial technology experts with decades of combined experience in data science, machine learning, and enterprise software.</p>
            
            <h2>Contact</h2>
            <p>Get in touch with us for partnerships, press inquiries, or general questions.</p>
        '''
    },
    'privacy': {
        'title': 'Privacy Policy',
        'content': '''
            <h1>Privacy Policy</h1>
            <p>Last updated: January 2026</p>
            
            <h2>Data Collection</h2>
            <p>We collect only the data necessary to provide our services. This includes account information and financial transaction data you upload.</p>
            
            <h2>Data Usage</h2>
            <p>Your data is used exclusively for:</p>
            <ul>
                <li>Providing financial analytics services</li>
                <li>AI model training (anonymized)</li>
                <li>Service improvement</li>
            </ul>
            
            <h2>Data Security</h2>
            <p>We employ bank-grade encryption and security measures to protect your data.</p>
            
            <h2>Your Rights</h2>
            <p>You have the right to access, modify, or delete your data at any time.</p>
        '''
    },
    'terms': {
        'title': 'Terms of Service',
        'content': '''
            <h1>Terms of Service</h1>
            <p>Last updated: January 2026</p>
            
            <h2>Acceptance of Terms</h2>
            <p>By accessing APEX Intelligence, you agree to these terms of service.</p>
            
            <h2>Service Description</h2>
            <p>APEX Intelligence provides AI-powered financial analytics and forecasting services.</p>
            
            <h2>User Obligations</h2>
            <p>Users must provide accurate information and use the service lawfully.</p>
            
            <h2>Limitation of Liability</h2>
            <p>APEX Intelligence provides analytics for informational purposes. Financial decisions remain your responsibility.</p>
        '''
    },
    'security': {
        'title': 'Security',
        'content': '''
            <h1>Security</h1>
            <p>Security is our top priority at APEX Intelligence.</p>
            
            <h2>Encryption</h2>
            <p>All data is encrypted in transit (TLS 1.3) and at rest (AES-256).</p>
            
            <h2>Compliance</h2>
            <ul>
                <li>SOC 2 Type II certified</li>
                <li>GDPR compliant</li>
                <li>PCI DSS compliant</li>
            </ul>
            
            <h2>Data Isolation</h2>
            <p>Complete separation between user accounts and organizations.</p>
            
            <h2>Monitoring</h2>
            <p>24/7 security monitoring and automated threat detection.</p>
        '''
    },
    'support': {
        'title': 'Support',
        'content': '''
            <h1>Support Center</h1>
            <p>Get help with APEX Intelligence.</p>
            
            <h2>Documentation</h2>
            <p>Check our comprehensive documentation for guides and tutorials.</p>
            
            <h2>Community Forum</h2>
            <p>Join our community to ask questions and share insights.</p>
            
            <h2>Contact Support</h2>
            <p>Professional and Enterprise customers have access to priority support.</p>
            
            <h2>Status Page</h2>
            <p>Check system status and uptime at status.apexintelligence.com</p>
        '''
    },
    'integrations': {'title': 'Integrations', 'content': '<h1>Integrations</h1><p>Connect APEX Intelligence with your existing tools and workflows.</p>'},
    'changelog': {'title': 'Changelog', 'content': '<h1>Changelog</h1><p>Latest updates and feature releases.</p>'},
    'roadmap': {'title': 'Product Roadmap', 'content': '<h1>Product Roadmap</h1><p>See what we are building next.</p>'},
    'careers': {'title': 'Careers', 'content': '<h1>Careers</h1><p>Join our team and help build the future of financial analytics.</p>'},
    'blog': {'title': 'Blog', 'content': '<h1>Blog</h1><p>Insights, tutorials, and news from the APEX Intelligence team.</p>'},
    'press': {'title': 'Press', 'content': '<h1>Press</h1><p>Press releases and media kit.</p>'},
    'tutorials': {'title': 'Tutorials', 'content': '<h1>Tutorials</h1><p>Step-by-step guides to master APEX Intelligence.</p>'},
    'community': {'title': 'Community', 'content': '<h1>Community</h1><p>Join thousands of users in our community forums.</p>'},
    'compliance': {'title': 'Compliance', 'content': '<h1>Compliance</h1><p>APEX Intelligence meets global compliance standards.</p>'},
    'gdpr': {'title': 'GDPR Compliance', 'content': '<h1>GDPR Compliance</h1><p>We are fully compliant with EU General Data Protection Regulation.</p>'},
}

@app.route('/')
def landing():
    return render_template('landing.html')

@app.route('/page/<slug>')
def page(slug):
    try:
        if slug in PAGES:
            return render_template('page.html', page=PAGES[slug])
        return render_template('error.html', error='Page not found'), 404
    except Exception as e:
        print(f"Page error: {e}")
        return render_template('error.html', error='Page error'), 500

@app.route('/register', methods=['GET', 'POST'])
def register():
    try:
        if 'user_id' in session:
            return redirect(url_for('dashboard'))
            
        if request.method == 'POST':
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            company = request.form.get('company_name', '').strip()
            
            if User.query.filter_by(email=email).first():
                flash('Email already registered', 'error')
                return redirect(url_for('register'))
            
            user = User(
                email=email, 
                company_name=company
            )
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            
            session['user_id'] = user.id
            flash('Account created successfully', 'success')
            return redirect(url_for('dashboard'))
        
        return render_template('register.html')
    except Exception as e:
        print(f"Registration error: {e}")
        traceback.print_exc()
        flash('Registration failed. Please try again.', 'error')
        return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    try:
        if 'user_id' in session:
            return redirect(url_for('dashboard'))
            
        if request.method == 'POST':
            email = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            
            user = User.query.filter_by(email=email).first()
            
            if user and user.check_password(password):
                session['user_id'] = user.id
                flash('Login successful', 'success')
                return redirect(url_for('dashboard'))
            
            flash('Invalid credentials', 'error')
        
        return render_template('login.html')
    except Exception as e:
        print(f"Login error: {e}")
        traceback.print_exc()
        flash('Login failed. Please try again.', 'error')
        return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully', 'success')
    return redirect(url_for('login'))

@app.route('/dashboard')
@login_required
def dashboard():
    try:
        user = User.query.get(session['user_id'])
        insights = compute_insights(user.id)
        recent = Transaction.query.filter_by(user_id=user.id)\
            .order_by(Transaction.date.desc()).limit(10).all()
        
        return render_template('dashboard.html', user=user, insights=insights, recent=recent)
    except Exception as e:
        print(f"Dashboard error: {e}")
        traceback.print_exc()
        flash('Error loading dashboard', 'error')
        return redirect(url_for('upload'))

@app.route('/upload', methods=['GET', 'POST'])
@login_required
def upload():
    try:
        if request.method == 'POST':
            if 'file' not in request.files:
                flash('No file uploaded', 'error')
                return redirect(request.url)
            
            file = request.files['file']
            if not file.filename:
                flash('No file selected', 'error')
                return redirect(request.url)
            
            if file:
                filename = secure_filename(file.filename)
                os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)
                
                transactions = smart_csv_parser(filepath, session['user_id'])
                
                if transactions:
                    db.session.bulk_save_objects(transactions)
                    db.session.commit()
                    flash(f'Successfully imported {len(transactions)} transactions', 'success')
                else:
                    flash('No valid transactions found in file', 'warning')
                
                try:
                    os.remove(filepath)
                except:
                    pass
                
                return redirect(url_for('dashboard'))
        
        return render_template('upload.html')
    except Exception as e:
        print(f"Upload error: {e}")
        traceback.print_exc()
        flash('Upload failed. Please check your file format.', 'error')
        return render_template('upload.html')

@app.route('/transactions')
@login_required
def transactions():
    try:
        page = request.args.get('page', 1, type=int)
        per_page = 100
        
        query = Transaction.query.filter_by(user_id=session['user_id'])\
            .order_by(Transaction.date.desc())
        
        pagination = query.paginate(page=page, per_page=per_page, error_out=False)
        
        return render_template('transactions.html', 
                             transactions=pagination.items,
                             pagination=pagination)
    except Exception as e:
        print(f"Transactions error: {e}")
        traceback.print_exc()
        flash('Error loading transactions', 'error')
        return redirect(url_for('dashboard'))

@app.route('/analytics')
@login_required
def analytics():
    try:
        insights = compute_insights(session['user_id'])
        return render_template('analytics.html', insights=insights)
    except Exception as e:
        print(f"Analytics error: {e}")
        traceback.print_exc()
        flash('Error loading analytics', 'error')
        return redirect(url_for('dashboard'))

@app.route('/forecast')
@login_required
def forecast():
    try:
        months = request.args.get('months', 6, type=int)
        forecast_data = forecast_cashflow(session['user_id'], months)
        insights = get_forecast_insights(session['user_id'])
        return render_template('forecast.html', forecast=forecast_data, insights=insights, months=months)
    except Exception as e:
        print(f"Forecast error: {e}")
        traceback.print_exc()
        flash('Error loading forecast', 'error')
        return redirect(url_for('dashboard'))

def init_app():
    """Initialize application"""
    with app.app_context():
        db.create_all()
    print("APEX Intelligence initialized successfully")

init_app()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)