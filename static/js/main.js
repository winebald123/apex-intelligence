// APEX Intelligence - Main JavaScript

document.addEventListener('DOMContentLoaded', () => {
    const alerts = document.querySelectorAll('.alert');
    alerts.forEach(alert => {
        setTimeout(() => {
            alert.style.opacity = '0';
            alert.style.transform = 'translateX(100px)';
            setTimeout(() => alert.remove(), 300);
        }, 5000);
    });
});

window.formatCurrency = (amount) => {
    return 'Rs ' + amount.toLocaleString('en-MU', { 
        minimumFractionDigits: 0,
        maximumFractionDigits: 0
    });
};

window.formatNumber = (num) => {
    return num.toLocaleString('en-MU');
};

console.log('%c APEX Intelligence ', 'background: #8b5cf6; color: #fff; font-size: 20px; padding: 10px;');
console.log('%c Financial Insights for Mauritian SMEs ', 'color: #9ca3af; font-size: 12px;');
