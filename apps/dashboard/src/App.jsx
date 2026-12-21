import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import AppLayout from './layouts/AppLayout.jsx'
import { useAuth } from './lib/auth.jsx'
import { Spinner } from './components/States.jsx'

import AiConfiguration from './pages/AiConfiguration.jsx'
import AiIntelligence from './pages/AiIntelligence.jsx'
import AuditLogs from './pages/AuditLogs.jsx'
import DataSources from './pages/DataSources.jsx'
import DocumentDetail from './pages/DocumentDetail.jsx'
import DomainExplorer from './pages/DomainExplorer.jsx'
import ExtractedKnowledge from './pages/ExtractedKnowledge.jsx'
import EvidenceReview from './pages/EvidenceReview.jsx'
import Documents from './pages/Documents.jsx'
import IngestionJobs from './pages/IngestionJobs.jsx'
import ImageLibrary from './pages/ImageLibrary.jsx'
import Inventory from './pages/Inventory.jsx'
import JobDetail from './pages/JobDetail.jsx'
import JobQueue from './pages/JobQueue.jsx'
import LanguageManagement from './pages/LanguageManagement.jsx'
import KnowledgeGraph from './pages/KnowledgeGraph.jsx'
import Login from './pages/Login.jsx'
import ModulePage from './pages/ModulePage.jsx'
import Overview from './pages/Overview.jsx'
import Packages from './pages/Packages.jsx'
import Publishing from './pages/Publishing.jsx'
import QualityReview from './pages/QualityReview.jsx'
import Research from './pages/Research.jsx'
import SourceDetail from './pages/SourceDetail.jsx'
import SourceIngestion from './pages/SourceIngestion.jsx'
import Species from './pages/Species.jsx'
import Submissions from './pages/Submissions.jsx'
import SystemSettings from './pages/SystemSettings.jsx'
import UrlHistory from './pages/UrlHistory.jsx'
import UsersAndRoles from './pages/UsersAndRoles.jsx'
import WebsiteCollector from './pages/WebsiteCollector.jsx'

function RequireAuth({ children }) {
  const { user, loading } = useAuth()
  const location = useLocation()
  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner className="h-5 w-5 text-foundry-600" />
      </div>
    )
  }
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />
  return children
}

// Screens awaiting a later milestone. Each states its real backing table count
// and the precondition for data to appear, rather than showing sample data.
const PENDING_MODULES = [
]

// The domain screens are views onto the knowledge graph filtered by entity
// type, not separate tables. The graph already holds the entity types, the
// relationships, the provenance and the review workflow, so a filtered view
// is a real screen on real data -- where seven CRUD screens over tables that
// nothing populates would have looked like features while showing nothing.
const DOMAIN_SCREENS = [
  {
    path: '/crops',
    title: 'Crop Database',
    description:
      'Crops and their varieties, with the soils they grow in, the nutrients they need and the pests and diseases that affect them.',
    entityTypes: ['crop', 'crop_variety', 'growth_stage', 'cultivation_method'],
  },
  {
    path: '/soil-nutrients',
    title: 'Soil and Nutrients',
    description:
      'Soil types, soil properties, nutrients, fertilizers and organic amendments, with the requirement values recorded exactly as their sources state them.',
    entityTypes: ['soil_type', 'soil_property', 'nutrient', 'fertilizer', 'organic_amendment'],
    note: 'A nutrient requirement that differs by region or season is kept as separately scoped knowledge, not resolved into one number.',
  },
  {
    path: '/diseases-pests',
    title: 'Diseases and Pests',
    description:
      'Diseases, pests, pathogens, symptoms and the treatments recorded against them.',
    entityTypes: ['disease', 'pest', 'pathogen', 'microorganism', 'symptom', 'treatment', 'preventive_measure'],
    highRisk: true,
  },
  {
    path: '/livestock',
    title: 'Livestock',
    description: 'Livestock and poultry recorded in the knowledge graph.',
    entityTypes: ['livestock', 'poultry'],
    highRisk: true,
  },
  {
    path: '/fisheries',
    title: 'Fisheries',
    description: 'Aquatic organisms and the water conditions recorded for them.',
    entityTypes: ['aquatic_organism'],
  },
  {
    path: '/forestry',
    title: 'Forestry',
    description: 'Trees and the species records behind them.',
    entityTypes: ['tree', 'species'],
  },
  {
    path: '/medicinal-plants',
    title: 'Medicinal Plants',
    description:
      'Medicinal plants recorded in the graph. Traditional uses and evidence-backed uses are held as separate claims and are never merged.',
    entityTypes: ['medicinal_plant'],
    note: 'Toxicity information is a claim like any other and must be reviewed before it is relied on.',
    highRisk: true,
  },
]


export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route
        element={
          <RequireAuth>
            <AppLayout />
          </RequireAuth>
        }
      >
        <Route index element={<Overview />} />
        <Route path="/sources" element={<DataSources />} />
        <Route path="/sources/:sourceId" element={<SourceDetail />} />
        <Route path="/sources/:sourceId/inventory" element={<Inventory />} />
        <Route path="/sources/:sourceId/ingestion" element={<SourceIngestion />} />
        <Route path="/collector" element={<WebsiteCollector />} />
        <Route path="/documents" element={<Documents />} />
        <Route path="/documents/:documentId" element={<DocumentDetail />} />
        <Route path="/species" element={<Species />} />
        <Route path="/knowledge-graph" element={<KnowledgeGraph />} />
        <Route path="/ai" element={<AiIntelligence />} />
        <Route path="/images" element={<ImageLibrary />} />
        <Route path="/research" element={<Research />} />
        <Route path="/knowledge" element={<ExtractedKnowledge />} />
        <Route path="/publishing" element={<Publishing />} />
        <Route path="/languages" element={<LanguageManagement />} />
        <Route path="/ai-configuration" element={<AiConfiguration />} />
        <Route path="/conflicts" element={<QualityReview mode="conflicts" />} />
        <Route path="/duplicates" element={<QualityReview mode="duplicates" />} />
        {DOMAIN_SCREENS.map((screen) => (
          <Route
            key={screen.path}
            path={screen.path}
            element={
              <DomainExplorer
                title={screen.title}
                description={screen.description}
                entityTypes={screen.entityTypes}
                note={screen.note}
                highRisk={screen.highRisk}
              />
            }
          />
        ))}
        <Route path="/review-queue" element={<EvidenceReview />} />
        <Route path="/submissions" element={<Submissions />} />
        <Route path="/jobs" element={<IngestionJobs />} />
        <Route path="/job-queue" element={<JobQueue />} />
        <Route path="/jobs/:jobId" element={<JobDetail />} />
        <Route path="/urls/:pageId" element={<UrlHistory />} />
        <Route path="/packages" element={<Packages />} />
        <Route path="/settings" element={<SystemSettings />} />
        <Route path="/users" element={<UsersAndRoles />} />
        <Route path="/audit-logs" element={<AuditLogs />} />
        {PENDING_MODULES.map((module) => (
          <Route
            key={module.path}
            path={module.path}
            element={
              <ModulePage
                moduleKey={module.moduleKey}
                title={module.title}
                countKey={module.countKey}
                requirement={module.requirement}
                milestoneWork={module.milestoneWork}
              />
            }
          />
        ))}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  )
}
