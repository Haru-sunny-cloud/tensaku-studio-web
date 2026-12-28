import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import 'gen-interface-jp/400.css';
import 'gen-interface-jp/500.css';
import 'gen-interface-jp/600.css';
import App from './App';
import { loadPaperFonts } from './lib/paperFonts';
import './index.css';
import './styles/t3.css';
import './styles/t3-marking.css';
import './styles/t3-home.css';
import './styles/t3-review.css';

const open = () => {
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
  void loadPaperFonts();
};

// リンクで開ける版だけ、先に作業役を用意する
if (import.meta.env.VITE_WEB) void import('./web').then(async ({ bootWeb }) => { if (await bootWeb()) open(); });
else open();
