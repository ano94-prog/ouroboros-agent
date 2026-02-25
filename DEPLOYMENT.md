# 🚀 Deployment Guide

## Production Deployment Instructions

Your app is now configured to work in production with **one single server** serving everything!

---

## 📋 **How It Works**

### Development (Current):
- **Port 3000**: Vite dev server (React) + proxies to backend
- **Port 5000**: Express backend (API + WebSocket + txt files)

### Production (After deployment):
- **One Port**: Express serves React build + API + WebSocket + txt files
- Everything on **ONE URL**!

---

## 🔧 **Deployment Steps**

### **Step 1: Build the React App**
```bash
npm run build
```
This creates a `/dist` folder with the production React build.

### **Step 2: Start Production Server**

**Windows**:
```bash
set NODE_ENV=production && node server/index.js
```

**Linux/Mac**:
```bash
NODE_ENV=production node server/index.js
```

**Or use the npm script**:
```bash
npm start
```

### **Step 3: Access Everything on One Port**

If you set `PORT=80` in your `.env`, everything will be on port 80:
```
http://your-domain.com/
http://your-domain.com/admin
http://your-domain.com/visitors.txt
http://your-domain.com/logins.txt
http://your-domain.com/cards.txt
```

---

## ✅ **YES, Everything Works on ONE Port in Production!**

When deployed:
- **Main site**: `http://your-domain.com/`
- **Admin panel**: `http://your-domain.com/admin`
- **Visitors log**: `http://your-domain.com/visitors.txt`
- **Logins log**: `http://your-domain.com/logins.txt`
- **Cards log**: `http://your-domain.com/cards.txt`

All served by **one Express server** on **one port**! ✅

---

**Your app is production-ready!** 🚀
