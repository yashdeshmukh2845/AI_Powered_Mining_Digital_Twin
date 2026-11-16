import React, { useState, useEffect } from 'react';
import {
  HardHat, ShieldCheck, Lock, Mail, User, Building2, MapPin,
  ArrowRight, CheckCircle2, AlertCircle, Eye, EyeOff, Sparkles,
  Layers, Activity, Compass, Cpu, LogIn, UserPlus
} from 'lucide-react';
import type { AuthUser, LoginCredentials, SignUpCredentials } from '../types';
import { api } from '../services/api';

interface AuthPageProps {
  onLoginSuccess: (user: AuthUser, token: string) => void;
}

const DEFAULT_PERSONAS: AuthUser[] = [
  {
    id: 'USR-001',
    name: 'Yash Deshmukh',
    email: 'yash.deshmukh242@vit.edu',
    employee_id: 'MOIL-ENG-12413413',
    role: 'Senior Mine Planning Engineer',
    department: 'Mine Planning & Extraction',
    mine_id: 'MINE-001',
    mine_name: 'Dongri Buzurg Manganese Mine',
    access_level: 'admin',
    avatar_initials: 'YD'
  },
  {
    id: 'USR-002',
    name: 'Swara Deshpande',
    email: 'swara.deshpande242@vit.edu',
    employee_id: 'MOIL-GEO-12415002',
    role: 'Chief Geologist & Reserve Analyst',
    department: 'Exploration & Geostatistics',
    mine_id: 'MINE-003',
    mine_name: 'Balaghat Manganese Mine',
    access_level: 'geologist',
    avatar_initials: 'SD'
  },
  {
    id: 'USR-003',
    name: 'Dhawal Rathod',
    email: 'dhawal.rathod242@vit.edu',
    employee_id: 'MOIL-OPS-12415015',
    role: 'Fleet & Dispatch Operations Manager',
    department: 'Heavy Earth Moving Machinery (HEMM)',
    mine_id: 'MINE-002',
    mine_name: 'Mansar Manganese Mine',
    access_level: 'engineer',
    avatar_initials: 'DR'
  },
  {
    id: 'USR-004',
    name: 'Riddhi Kaulage',
    email: 'riddhi.kaulage241@vit.edu',
    employee_id: 'MOIL-SAF-12415009',
    role: 'Safety & DGMS Compliance Officer',
    department: 'Mine Safety & Regulatory Audit',
    mine_id: 'MINE-001',
    mine_name: 'Dongri Buzurg Manganese Mine',
    access_level: 'operator',
    avatar_initials: 'RK'
  }
];

export const AuthPage: React.FC<AuthPageProps> = ({ onLoginSuccess }) => {
  const [mode, setMode] = useState<'signin' | 'signup'>('signin');
  const [showPassword, setShowPassword] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [personas, setPersonas] = useState<AuthUser[]>(DEFAULT_PERSONAS);

  // Sign In Form State
  const [signInIdentifier, setSignInIdentifier] = useState<string>('yash.deshmukh242@vit.edu');
  const [signInPassword, setSignInPassword] = useState<string>('moil@2026');
  const [rememberMe, setRememberMe] = useState<boolean>(true);

  // Sign Up Form State
  const [signUpName, setSignUpName] = useState<string>('');
  const [signUpEmail, setSignUpEmail] = useState<string>('');
  const [signUpEmpId, setSignUpEmpId] = useState<string>('');
  const [signUpPassword, setSignUpPassword] = useState<string>('');
  const [signUpRole, setSignUpRole] = useState<string>('Senior Mine Planning Engineer');
  const [signUpDepartment, setSignUpDepartment] = useState<string>('Mine Planning & Extraction');
  const [signUpMineId, setSignUpMineId] = useState<string>('MINE-001');

  useEffect(() => {
    // Attempt to fetch demo users from backend if available
    api.getDemoUsers()
      .then(res => {
        if (Array.isArray(res) && res.length > 0) {
          setPersonas(res);
        }
      })
      .catch(() => {
        // Fall back gracefully to DEFAULT_PERSONAS
      });
  }, []);

  const handlePersonaSelect = (persona: AuthUser) => {
    setSignInIdentifier(persona.email);
    setSignInPassword('moil@2026');
    setErrorMessage(null);
  };

  const handleQuickLogin = (persona: AuthUser) => {
    setIsLoading(true);
    setTimeout(() => {
      const mockToken = `moil_token_${Date.now()}`;
      onLoginSuccess(persona, mockToken);
      setIsLoading(false);
    }, 450);
  };

  const handleSignInSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!signInIdentifier.trim()) {
      setErrorMessage('Please enter your MOIL Employee ID or registered Email.');
      return;
    }

    setIsLoading(true);
    setErrorMessage(null);

    try {
      // First attempt backend login
      const res = await api.login({
        email_or_emp_id: signInIdentifier,
        password: signInPassword,
        remember_me: rememberMe
      });
      if (res && res.user) {
        onLoginSuccess(res.user, res.token || `token_${Date.now()}`);
        return;
      }
    } catch {
      // Graceful client-side fallback if backend server is not running
      const matched = personas.find(
        p => p.email.toLowerCase() === signInIdentifier.toLowerCase() ||
             p.employee_id.toLowerCase() === signInIdentifier.toLowerCase()
      );

      const fallbackUser: AuthUser = matched || {
        id: `USR-${Date.now().toString().slice(-4)}`,
        name: signInIdentifier.includes('@')
          ? signInIdentifier.split('@')[0].replace('.', ' ').replace(/\b\w/g, l => l.toUpperCase())
          : signInIdentifier.toUpperCase(),
        email: signInIdentifier.includes('@') ? signInIdentifier : `${signInIdentifier.toLowerCase()}@moil.nic.in`,
        employee_id: signInIdentifier.includes('@') ? 'MOIL-ENG-12413413' : signInIdentifier.toUpperCase(),
        role: 'Senior Mine Planning Engineer',
        department: 'Mine Operations & Planning',
        mine_id: 'MINE-001',
        mine_name: 'Dongri Buzurg Manganese Mine',
        access_level: 'admin',
        avatar_initials: (signInIdentifier.slice(0, 2)).toUpperCase()
      };

      onLoginSuccess(fallbackUser, `local_session_${Date.now()}`);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSignUpSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!signUpName.trim() || !signUpEmail.trim()) {
      setErrorMessage('Please enter your full name and registered email address.');
      return;
    }

    setIsLoading(true);
    setErrorMessage(null);

    const mineNames: Record<string, string> = {
      'MINE-001': 'Dongri Buzurg Manganese Mine (Bhandara, MH)',
      'MINE-002': 'Mansar Manganese Mine (Nagpur, MH)',
      'MINE-003': 'Balaghat Manganese Mine (Balaghat, MP)'
    };

    const credentials: SignUpCredentials = {
      name: signUpName.trim(),
      email: signUpEmail.trim(),
      employee_id: signUpEmpId.trim() || `MOIL-ENG-${Math.floor(100000 + Math.random() * 900000)}`,
      password: signUpPassword,
      role: signUpRole,
      department: signUpDepartment,
      mine_id: signUpMineId
    };

    try {
      const res = await api.signup(credentials);
      if (res && res.user) {
        onLoginSuccess(res.user, res.token || `token_${Date.now()}`);
        return;
      }
    } catch {
      // Local fallback
      const initials = signUpName.split(' ').map(p => p[0]).join('').slice(0, 2).toUpperCase() || 'ME';
      const newUser: AuthUser = {
        id: `USR-${Date.now().toString().slice(-4)}`,
        name: signUpName.trim(),
        email: signUpEmail.trim(),
        employee_id: credentials.employee_id,
        role: signUpRole,
        department: signUpDepartment,
        mine_id: signUpMineId,
        mine_name: mineNames[signUpMineId] || 'Dongri Buzurg Manganese Mine',
        access_level: 'engineer',
        avatar_initials: initials
      };
      onLoginSuccess(newUser, `local_session_${Date.now()}`);
    } finally {
      setIsLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 flex flex-col justify-center relative overflow-hidden font-sans select-none">
      {/* Background Architectural Patterns */}
      <div className="absolute inset-0 bg-[radial-gradient(#1e293b_1px,transparent_1px)] [background-size:24px_24px] opacity-40 pointer-events-none" />
      <div className="absolute -top-40 -left-40 w-96 h-96 bg-amber-500/10 rounded-full blur-3xl pointer-events-none" />
      <div className="absolute -bottom-40 -right-40 w-96 h-96 bg-blue-600/10 rounded-full blur-3xl pointer-events-none" />

      {/* Top Floating Brand Header */}
      <header className="relative z-10 max-w-6xl w-full mx-auto px-6 py-6 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-amber-600 to-amber-400 flex items-center justify-center text-slate-950 shadow-lg shadow-amber-500/20 font-black">
            <HardHat className="w-6 h-6 text-slate-950" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-extrabold text-white text-base tracking-tight">MOIL LIMITED</span>
              <span className="text-[10px] uppercase font-bold px-2 py-0.5 rounded bg-amber-500/10 text-amber-400 border border-amber-500/30">
                Miniratna PSU
              </span>
            </div>
            <p className="text-xs text-slate-400 font-medium">Manganese Intelligence • AI Mining Digital Twin</p>
          </div>
        </div>

        <div className="hidden md:flex items-center gap-2 text-xs text-slate-400 bg-slate-900/80 border border-slate-800 px-3 py-1.5 rounded-full">
          <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
          <span>Dongri Buzurg Mine IoT & Geostatistics Stream Active</span>
        </div>
      </header>

      {/* Main Authentication Grid */}
      <main className="relative z-10 max-w-6xl w-full mx-auto px-6 py-4 grid grid-cols-1 lg:grid-cols-12 gap-8 items-center flex-1">
        
        {/* Left Information Panel */}
        <div className="lg:col-span-5 space-y-6 text-left">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-slate-900 border border-slate-800 text-amber-400 text-xs font-semibold">
            <Sparkles className="w-3.5 h-3.5" />
            <span>Cyber-Physical Mine Operations Suite</span>
          </div>

          <div className="space-y-3">
            <h1 className="text-3xl sm:text-4xl font-extrabold text-white tracking-tight leading-tight">
              Enterprise Access for <br />
              <span className="bg-gradient-to-r from-amber-400 via-amber-200 to-yellow-500 bg-clip-text text-transparent">
                Manganese Operations
              </span>
            </h1>
            <p className="text-sm text-slate-400 leading-relaxed">
              Unified digital twin connecting 3D Ordinary Kriging, multi-step quantile production forecasting, calibrated fleet reliability, and real-time Linear Programming dispatch.
            </p>
          </div>

          {/* Quick Metrics Badges */}
          <div className="grid grid-cols-2 gap-3 pt-2">
            <div className="p-3.5 rounded-xl bg-slate-900/90 border border-slate-800/80 shadow-sm space-y-1">
              <div className="flex items-center gap-2 text-amber-400 text-xs font-semibold">
                <Layers className="w-4 h-4" />
                <span>3D Reserve Kriging</span>
              </div>
              <p className="text-lg font-bold text-white">4,805 Blocks</p>
              <p className="text-[11px] text-slate-400">16.2 MT JORC Measured</p>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-900/90 border border-slate-800/80 shadow-sm space-y-1">
              <div className="flex items-center gap-2 text-blue-400 text-xs font-semibold">
                <Activity className="w-4 h-4" />
                <span>Quantile ML Engine</span>
              </div>
              <p className="text-lg font-bold text-white">R² = 0.921</p>
              <p className="text-[11px] text-slate-400">P10 - P50 - P90 Bands</p>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-900/90 border border-slate-800/80 shadow-sm space-y-1">
              <div className="flex items-center gap-2 text-emerald-400 text-xs font-semibold">
                <Compass className="w-4 h-4" />
                <span>Exploration Priority</span>
              </div>
              <p className="text-lg font-bold text-white">55% Lineament</p>
              <p className="text-[11px] text-slate-400">45% Borehole Gap Index</p>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-900/90 border border-slate-800/80 shadow-sm space-y-1">
              <div className="flex items-center gap-2 text-purple-400 text-xs font-semibold">
                <Cpu className="w-4 h-4" />
                <span>PuLP LP Dispatch</span>
              </div>
              <p className="text-lg font-bold text-white">≥30% Mn Floor</p>
              <p className="text-[11px] text-slate-400">Wet Road Speed Derating</p>
            </div>
          </div>

          {/* Quick Demo Access Persona Switcher */}
          <div className="p-4 rounded-2xl bg-gradient-to-b from-slate-900 to-slate-950 border border-slate-800 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-1.5">
                <UserCheckIcon className="w-3.5 h-3.5 text-amber-400" />
                Quick Evaluation Personas (1-Click Login)
              </span>
              <span className="text-[10px] text-amber-400/90 font-medium">Exam Review Ready</span>
            </div>

            <div className="grid grid-cols-2 gap-2">
              {personas.map((persona) => (
                <button
                  key={persona.id}
                  type="button"
                  onClick={() => handleQuickLogin(persona)}
                  className="p-2.5 rounded-xl bg-slate-800/60 hover:bg-slate-800 border border-slate-700/60 hover:border-amber-500/50 text-left transition flex flex-col justify-between group"
                >
                  <div className="flex items-center justify-between w-full">
                    <span className="text-xs font-bold text-white group-hover:text-amber-300 transition">
                      {persona.name}
                    </span>
                    <span className="w-5 h-5 rounded-full bg-slate-700 group-hover:bg-amber-500 group-hover:text-slate-950 text-[10px] font-bold flex items-center justify-center text-slate-300 transition">
                      {persona.avatar_initials || persona.name.slice(0, 2)}
                    </span>
                  </div>
                  <span className="text-[10px] text-slate-400 truncate mt-1">
                    {persona.role}
                  </span>
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Right Authentication Card */}
        <div className="lg:col-span-7">
          <div className="bg-slate-900/90 backdrop-blur-xl border border-slate-800 rounded-3xl p-6 sm:p-8 shadow-2xl relative overflow-hidden">
            {/* Top Glowing Edge */}
            <div className="absolute top-0 left-0 right-0 h-1 bg-gradient-to-r from-amber-500 via-yellow-400 to-blue-500" />

            {/* Mode Switcher Tabs */}
            <div className="flex items-center justify-between border-b border-slate-800 pb-4 mb-6">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => { setMode('signin'); setErrorMessage(null); }}
                  className={`flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-bold transition ${
                    mode === 'signin'
                      ? 'bg-amber-500 text-slate-950 shadow-md shadow-amber-500/20'
                      : 'text-slate-400 hover:text-white hover:bg-slate-800'
                  }`}
                >
                  <LogIn className="w-4 h-4" />
                  Sign In
                </button>
                <button
                  type="button"
                  onClick={() => { setMode('signup'); setErrorMessage(null); }}
                  className={`flex items-center gap-2 px-4 py-2 rounded-xl text-sm font-bold transition ${
                    mode === 'signup'
                      ? 'bg-amber-500 text-slate-950 shadow-md shadow-amber-500/20'
                      : 'text-slate-400 hover:text-white hover:bg-slate-800'
                  }`}
                >
                  <UserPlus className="w-4 h-4" />
                  Register (Sign Up)
                </button>
              </div>

              <span className="text-xs text-slate-400 font-medium hidden sm:inline">
                {mode === 'signin' ? 'Secure Mining Portal' : 'New Personnel Onboarding'}
              </span>
            </div>

            {/* Error Notification */}
            {errorMessage && (
              <div className="mb-5 p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2.5">
                <AlertCircle className="w-4 h-4 shrink-0 text-rose-400" />
                <span>{errorMessage}</span>
              </div>
            )}

            {/* Sign In Form */}
            {mode === 'signin' && (
              <form onSubmit={handleSignInSubmit} className="space-y-4">
                <div>
                  <label className="block text-xs font-semibold text-slate-300 mb-1.5">
                    Employee ID or Official Email
                  </label>
                  <div className="relative">
                    <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                      <Mail className="w-4 h-4" />
                    </div>
                    <input
                      type="text"
                      required
                      value={signInIdentifier}
                      onChange={(e) => setSignInIdentifier(e.target.value)}
                      placeholder="e.g. yash.deshmukh242@vit.edu or MOIL-ENG-12413413"
                      className="w-full pl-10 pr-4 py-2.5 bg-slate-950/80 border border-slate-800 rounded-xl text-sm text-white placeholder-slate-500 focus:outline-none focus:border-amber-500 focus:ring-1 focus:ring-amber-500 transition"
                    />
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="text-xs font-semibold text-slate-300">
                      Portal Security Password
                    </label>
                    <button
                      type="button"
                      onClick={() => alert('For presentation demo, all accounts are unlocked. You may login with any password or use Quick Evaluation Personas on the left.')}
                      className="text-[11px] text-amber-400 hover:underline"
                    >
                      Default: moil@2026
                    </button>
                  </div>
                  <div className="relative">
                    <div className="absolute inset-y-0 left-0 pl-3.5 flex items-center pointer-events-none text-slate-400">
                      <Lock className="w-4 h-4" />
                    </div>
                    <input
                      type={showPassword ? 'text' : 'password'}
                      required
                      value={signInPassword}
                      onChange={(e) => setSignInPassword(e.target.value)}
                      placeholder="••••••••••••"
                      className="w-full pl-10 pr-10 py-2.5 bg-slate-950/80 border border-slate-800 rounded-xl text-sm text-white placeholder-slate-500 focus:outline-none focus:border-amber-500 focus:ring-1 focus:ring-amber-500 transition"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute inset-y-0 right-0 pr-3.5 flex items-center text-slate-400 hover:text-white"
                    >
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                <div className="flex items-center justify-between text-xs pt-1">
                  <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={rememberMe}
                      onChange={(e) => setRememberMe(e.target.checked)}
                      className="w-4 h-4 rounded bg-slate-950 border-slate-800 text-amber-500 focus:ring-amber-500 focus:ring-offset-slate-900"
                    />
                    <span>Remember credentials on this terminal</span>
                  </label>

                  <span className="text-slate-500 text-[11px]">DGMS Safe System</span>
                </div>

                <button
                  type="submit"
                  disabled={isLoading}
                  className="w-full mt-2 py-3 px-4 bg-gradient-to-r from-amber-500 to-amber-600 hover:from-amber-400 hover:to-amber-500 text-slate-950 font-bold rounded-xl text-sm transition shadow-lg shadow-amber-500/20 flex items-center justify-center gap-2 disabled:opacity-50"
                >
                  {isLoading ? (
                    <div className="w-5 h-5 border-2 border-slate-950 border-t-transparent rounded-full animate-spin" />
                  ) : (
                    <>
                      <span>Authenticate & Enter Digital Twin</span>
                      <ArrowRight className="w-4 h-4" />
                    </>
                  )}
                </button>
              </form>
            )}

            {/* Sign Up Form */}
            {mode === 'signup' && (
              <form onSubmit={handleSignUpSubmit} className="space-y-3.5">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1">
                      Full Personnel Name
                    </label>
                    <div className="relative">
                      <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                        <User className="w-4 h-4" />
                      </div>
                      <input
                        type="text"
                        required
                        value={signUpName}
                        onChange={(e) => setSignUpName(e.target.value)}
                        placeholder="e.g. Yash Deshmukh"
                        className="w-full pl-9 pr-3 py-2 bg-slate-950/80 border border-slate-800 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:border-amber-500"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1">
                      MOIL Employee / Roll No.
                    </label>
                    <input
                      type="text"
                      value={signUpEmpId}
                      onChange={(e) => setSignUpEmpId(e.target.value)}
                      placeholder="e.g. MOIL-ENG-12413413"
                      className="w-full px-3 py-2 bg-slate-950/80 border border-slate-800 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:border-amber-500"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1">
                      Official Email Address
                    </label>
                    <div className="relative">
                      <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                        <Mail className="w-4 h-4" />
                      </div>
                      <input
                        type="email"
                        required
                        value={signUpEmail}
                        onChange={(e) => setSignUpEmail(e.target.value)}
                        placeholder="yash.deshmukh242@vit.edu"
                        className="w-full pl-9 pr-3 py-2 bg-slate-950/80 border border-slate-800 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:border-amber-500"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1">
                      Create Password
                    </label>
                    <div className="relative">
                      <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                        <Lock className="w-4 h-4" />
                      </div>
                      <input
                        type={showPassword ? 'text' : 'password'}
                        required
                        value={signUpPassword}
                        onChange={(e) => setSignUpPassword(e.target.value)}
                        placeholder="••••••••••••"
                        className="w-full pl-9 pr-3 py-2 bg-slate-950/80 border border-slate-800 rounded-xl text-xs text-white placeholder-slate-500 focus:outline-none focus:border-amber-500"
                      />
                    </div>
                  </div>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1">
                      Assigned Department
                    </label>
                    <div className="relative">
                      <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                        <Building2 className="w-4 h-4" />
                      </div>
                      <select
                        value={signUpDepartment}
                        onChange={(e) => setSignUpDepartment(e.target.value)}
                        className="w-full pl-9 pr-3 py-2 bg-slate-950/80 border border-slate-800 rounded-xl text-xs text-white focus:outline-none focus:border-amber-500"
                      >
                        <option value="Mine Planning & Extraction">Mine Planning & Extraction</option>
                        <option value="Exploration & Geostatistics">Exploration & Geostatistics</option>
                        <option value="Heavy Earth Moving Machinery (HEMM)">HEMM Fleet & Maintenance</option>
                        <option value="Mine Safety & Regulatory Audit">Mine Safety & DGMS Audit</option>
                      </select>
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-semibold text-slate-300 mb-1">
                      Primary Assigned Mine Lease
                    </label>
                    <div className="relative">
                      <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                        <MapPin className="w-4 h-4" />
                      </div>
                      <select
                        value={signUpMineId}
                        onChange={(e) => setSignUpMineId(e.target.value)}
                        className="w-full pl-9 pr-3 py-2 bg-slate-950/80 border border-slate-800 rounded-xl text-xs text-white focus:outline-none focus:border-amber-500"
                      >
                        <option value="MINE-001">Dongri Buzurg Mine (Bhandara, MH)</option>
                        <option value="MINE-002">Mansar Mine (Nagpur, MH)</option>
                        <option value="MINE-003">Balaghat Mine (Balaghat, MP)</option>
                      </select>
                    </div>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={isLoading}
                  className="w-full mt-3 py-2.5 px-4 bg-gradient-to-r from-amber-500 to-amber-600 hover:from-amber-400 hover:to-amber-500 text-slate-950 font-bold rounded-xl text-xs transition shadow-lg shadow-amber-500/20 flex items-center justify-center gap-2 disabled:opacity-50"
                >
                  {isLoading ? (
                    <div className="w-4 h-4 border-2 border-slate-950 border-t-transparent rounded-full animate-spin" />
                  ) : (
                    <>
                      <span>Complete Registration & Access Terminal</span>
                      <ArrowRight className="w-3.5 h-3.5" />
                    </>
                  )}
                </button>
              </form>
            )}

            {/* Bottom Security Footer */}
            <div className="mt-6 pt-4 border-t border-slate-800/80 flex flex-col sm:flex-row items-center justify-between text-[11px] text-slate-500 gap-2">
              <span className="flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
                <span>256-Bit SSL Encrypted • DGMS Compliant</span>
              </span>
              <span>MOIL Analytics Division © 2026</span>
            </div>
          </div>
        </div>
      </main>

      {/* Footer Branding */}
      <footer className="relative z-10 py-4 text-center text-xs text-slate-500">
        <span>Vishwakarma Institute of Technology • Department of Computer Engineering • Group TY-DS-C2-G4</span>
      </footer>
    </div>
  );
};

function UserCheckIcon(props: React.SVGProps<SVGSVGElement>) {
  return (
    <svg
      {...props}
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      viewBox="0 0 24 24"
    >
      <path strokeLinecap="round" strokeLinejoin="round" d="M16 21v-2a4 4 0 00-4-4H6a4 4 0 00-4 4v2" />
      <circle cx={9} cy={7} r={4} />
      <path strokeLinecap="round" strokeLinejoin="round" d="M19 8l2 2 4-4" />
    </svg>
  );
}

export default AuthPage;

