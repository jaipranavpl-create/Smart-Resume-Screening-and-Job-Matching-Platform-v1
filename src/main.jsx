import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App.jsx';
import './styles.css';
import './extra.css';
import './companies.css';
import './feed.css';
import './auth.css';
import './landing.css';

createRoot(document.getElementById('root')).render(<React.StrictMode><App /></React.StrictMode>);
