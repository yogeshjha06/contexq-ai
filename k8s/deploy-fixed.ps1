# ContexQ Kubernetes Deployment Script (Fixed Version)
# This script deploys the stack with proper initialization and dependency handling

param(
    [Parameter(Mandatory=$false)]
    [ValidateSet('deploy', 'status', 'logs', 'port-forward', 'cleanup', 'restart', 'init-only')]
    [string]$Action = 'deploy',
    
    [Parameter(Mandatory=$false)]
    [string]$Service = 'all',
    
    [Parameter(Mandatory=$false)]
    [switch]$BuildImage = $false,
    
    [Parameter(Mandatory=$false)]
    [switch]$SkipInit = $false
)

$NAMESPACE = "contexq"
$IMAGE_NAME = "contexq-unified:latest"

function Write-ColorOutput {
    param([string]$Message, [string]$Color = "White")
    Write-Host $Message -ForegroundColor $Color
}

function Build-DockerImage {
    Write-ColorOutput "`n=== Building Docker Image ===" "Cyan"
    docker build -f Dockerfile.unified -t $IMAGE_NAME .
    if ($LASTEXITCODE -eq 0) {
        Write-ColorOutput "✓ Image built successfully" "Green"
    } else {
        Write-ColorOutput "✗ Image build failed" "Red"
        exit 1
    }
}

function Deploy-Infrastructure {
    Write-ColorOutput "`n=== Deploying Infrastructure (PostgreSQL, MinIO, Milvus) ===" "Cyan"
    
    # Deploy namespace, secrets, configmaps, PVCs, and base infrastructure
    kubectl apply -f k8s/contexq-full-stack.yaml
    
    Write-ColorOutput "Waiting for infrastructure pods to be ready..." "Yellow"
    Start-Sleep -Seconds 10
    
    # Wait for PostgreSQL
    Write-ColorOutput "Waiting for PostgreSQL..." "Yellow"
    kubectl wait --for=condition=ready pod -l app=postgres -n $NAMESPACE --timeout=300s
    Write-ColorOutput "✓ PostgreSQL is ready" "Green"
    
    # Wait for MinIO
    Write-ColorOutput "Waiting for MinIO..." "Yellow"
    kubectl wait --for=condition=ready pod -l app=minio -n $NAMESPACE --timeout=300s
    Write-ColorOutput "✓ MinIO is ready" "Green"
    
    # Wait for Milvus
    Write-ColorOutput "Waiting for Milvus..." "Yellow"
    kubectl wait --for=condition=ready pod -l app=milvus -n $NAMESPACE --timeout=300s
    Write-ColorOutput "✓ Milvus is ready" "Green"
}

function Run-InitJobs {
    Write-ColorOutput "`n=== Running Initialization Jobs ===" "Cyan"
    
    # Delete old jobs if they exist
    kubectl delete job -n $NAMESPACE init-minio-bucket --ignore-not-found=true
    kubectl delete job -n $NAMESPACE init-iceberg-schema --ignore-not-found=true
    
    # Apply init jobs
    kubectl apply -f k8s/init-jobs.yaml
    
    # Wait for MinIO bucket creation
    Write-ColorOutput "Creating MinIO buckets..." "Yellow"
    kubectl wait --for=condition=complete job/init-minio-bucket -n $NAMESPACE --timeout=120s
    if ($LASTEXITCODE -eq 0) {
        Write-ColorOutput "✓ MinIO buckets created" "Green"
        kubectl logs -n $NAMESPACE job/init-minio-bucket
    } else {
        Write-ColorOutput "✗ MinIO bucket creation failed" "Red"
        kubectl logs -n $NAMESPACE job/init-minio-bucket
    }
    
    # Wait for Iceberg schema initialization
    Write-ColorOutput "Initializing Iceberg catalog schema..." "Yellow"
    kubectl wait --for=condition=complete job/init-iceberg-schema -n $NAMESPACE --timeout=120s
    if ($LASTEXITCODE -eq 0) {
        Write-ColorOutput "✓ Iceberg schema initialized" "Green"
        kubectl logs -n $NAMESPACE job/init-iceberg-schema
    } else {
        Write-ColorOutput "✗ Iceberg schema initialization failed" "Red"
        kubectl logs -n $NAMESPACE job/init-iceberg-schema
    }
}

function Deploy-Applications {
    Write-ColorOutput "`n=== Deploying Applications (Iceberg REST, API) ===" "Cyan"
    
    # Iceberg REST and API are already in the main manifest
    # Just need to wait for them to be ready
    
    Write-ColorOutput "Waiting for Iceberg REST..." "Yellow"
    kubectl wait --for=condition=ready pod -l app=iceberg-rest -n $NAMESPACE --timeout=300s
    Write-ColorOutput "✓ Iceberg REST is ready" "Green"
    
    Write-ColorOutput "Waiting for ContexQ API..." "Yellow"
    kubectl wait --for=condition=ready pod -l app=contexq-api -n $NAMESPACE --timeout=300s
    Write-ColorOutput "✓ ContexQ API is ready" "Green"
}

function Deploy-Stack {
    Write-ColorOutput "`n=== Deploying ContexQ Stack ===" "Cyan"
    
    if ($BuildImage) {
        Build-DockerImage
    }
    
    # Step 1: Deploy infrastructure
    Deploy-Infrastructure
    
    # Step 2: Run initialization jobs
    if (-not $SkipInit) {
        Run-InitJobs
    }
    
    # Step 3: Wait for applications (they're already deployed, just wait)
    Deploy-Applications
    
    Write-ColorOutput "`n✓ All services are ready!" "Green"
    Show-Status
    Show-AccessInfo
}

function Show-Status {
    Write-ColorOutput "`n=== ContexQ Stack Status ===" "Cyan"
    
    Write-ColorOutput "`nPods:" "Yellow"
    kubectl get pods -n $NAMESPACE
    
    Write-ColorOutput "`nServices:" "Yellow"
    kubectl get svc -n $NAMESPACE
    
    Write-ColorOutput "`nJobs:" "Yellow"
    kubectl get jobs -n $NAMESPACE
}

function Show-AccessInfo {
    Write-ColorOutput "`n=== Access Information ===" "Cyan"
    Write-ColorOutput "`nTo access the services, run:" "Yellow"
    Write-ColorOutput "  .\k8s\deploy-fixed.ps1 -Action port-forward -Service all`n" "White"
    
    Write-ColorOutput "Or manually:" "Yellow"
    Write-ColorOutput "  kubectl port-forward -n contexq svc/contexq-api 8080:8080" "White"
    Write-ColorOutput "  Then open: http://localhost:8080`n" "Green"
}

function Show-Logs {
    Write-ColorOutput "`n=== Service Logs ===" "Cyan"
    
    $services = @{
        'postgres' = 'app=postgres'
        'minio' = 'app=minio'
        'milvus' = 'app=milvus'
        'iceberg-rest' = 'app=iceberg-rest'
        'api' = 'app=contexq-api'
    }
    
    if ($Service -eq 'all') {
        foreach ($svc in $services.Keys) {
            Write-ColorOutput "`n--- $svc logs ---" "Yellow"
            kubectl logs -n $NAMESPACE -l $services[$svc] --tail=20
        }
    } elseif ($services.ContainsKey($Service)) {
        kubectl logs -n $NAMESPACE -l $services[$Service] --tail=50 -f
    } else {
        Write-ColorOutput "Unknown service: $Service" "Red"
        Write-ColorOutput "Available services: postgres, minio, milvus, iceberg-rest, api, all" "Yellow"
    }
}

function Start-PortForward {
    Write-ColorOutput "`n=== Starting Port Forwarding ===" "Cyan"
    
    $ports = @{
        'api' = @{ service = 'contexq-api'; port = '8080:8080' }
        'minio' = @{ service = 'minio'; port = '9001:9001' }
        'postgres' = @{ service = 'postgres'; port = '5432:5432' }
        'milvus' = @{ service = 'milvus'; port = '19530:19530' }
        'iceberg' = @{ service = 'iceberg-rest'; port = '8181:8181' }
    }
    
    if ($Service -eq 'all') {
        Write-ColorOutput "Starting port forwarding for all services..." "Yellow"
        Write-ColorOutput "Press Ctrl+C to stop all port forwards`n" "Yellow"
        
        $jobs = @()
        foreach ($svc in $ports.Keys) {
            $svcName = $ports[$svc].service
            $portMap = $ports[$svc].port
            Write-ColorOutput "Forwarding $svc ($portMap)..." "Green"
            $jobs += Start-Job -ScriptBlock {
                param($ns, $svc, $port)
                kubectl port-forward -n $ns svc/$svc $port
            } -ArgumentList $NAMESPACE, $svcName, $portMap
        }
        
        Write-ColorOutput "`nAccess URLs:" "Cyan"
        Write-ColorOutput "  API/Web UI:      http://localhost:8080" "White"
        Write-ColorOutput "  MinIO Console:   http://localhost:9001 (admin/password123)" "White"
        Write-ColorOutput "  PostgreSQL:      localhost:5432" "White"
        Write-ColorOutput "  Milvus:          localhost:19530" "White"
        Write-ColorOutput "  Iceberg REST:    http://localhost:8181" "White"
        
        # Wait for user to stop
        Wait-Job -Job $jobs
        
    } elseif ($ports.ContainsKey($Service)) {
        $svcName = $ports[$Service].service
        $portMap = $ports[$Service].port
        Write-ColorOutput "Forwarding $Service ($portMap)..." "Green"
        kubectl port-forward -n $NAMESPACE svc/$svcName $portMap
    } else {
        Write-ColorOutput "Unknown service: $Service" "Red"
        Write-ColorOutput "Available services: api, minio, postgres, milvus, iceberg, all" "Yellow"
    }
}

function Restart-Service {
    Write-ColorOutput "`n=== Restarting Services ===" "Cyan"
    
    $deployments = @{
        'postgres' = 'postgres'
        'minio' = 'minio'
        'milvus' = 'milvus'
        'iceberg-rest' = 'iceberg-rest'
        'api' = 'contexq-api'
    }
    
    if ($Service -eq 'all') {
        foreach ($deploy in $deployments.Values) {
            Write-ColorOutput "Restarting $deploy..." "Yellow"
            kubectl rollout restart deployment/$deploy -n $NAMESPACE
        }
    } elseif ($deployments.ContainsKey($Service)) {
        kubectl rollout restart deployment/$deployments[$Service] -n $NAMESPACE
    } else {
        Write-ColorOutput "Unknown service: $Service" "Red"
        Write-ColorOutput "Available services: postgres, minio, milvus, iceberg-rest, api, all" "Yellow"
    }
}

function Cleanup-Stack {
    Write-ColorOutput "`n=== Cleaning Up ContexQ Stack ===" "Cyan"
    Write-ColorOutput "WARNING: This will delete all resources and data!" "Red"
    
    $confirmation = Read-Host "Are you sure you want to continue? (yes/no)"
    if ($confirmation -ne 'yes') {
        Write-ColorOutput "Cleanup cancelled" "Yellow"
        return
    }
    
    Write-ColorOutput "Deleting init jobs..." "Yellow"
    kubectl delete -f k8s/init-jobs.yaml --ignore-not-found=true
    
    Write-ColorOutput "Deleting all resources..." "Yellow"
    kubectl delete -f k8s/contexq-full-stack.yaml
    
    Write-ColorOutput "Deleting namespace..." "Yellow"
    kubectl delete namespace $NAMESPACE
    
    Write-ColorOutput "✓ Cleanup complete" "Green"
}

# Main execution
Write-ColorOutput @"

   ____            _            ___  
  / ___|___  _ __ | |_ _____  _/ _ \ 
 | |   / _ \| '_ \| __/ _ \ \/ / | | |
 | |__| (_) | | | | ||  __/>  <| |_| |
  \____\___/|_| |_|\__\___/_/\_\\__\_\
                                      
  Kubernetes Deployment Manager (Fixed)
"@ "Cyan"

switch ($Action) {
    'deploy' {
        Deploy-Stack
    }
    'init-only' {
        Run-InitJobs
    }
    'status' {
        Show-Status
    }
    'logs' {
        Show-Logs
    }
    'port-forward' {
        Start-PortForward
    }
    'restart' {
        Restart-Service
    }
    'cleanup' {
        Cleanup-Stack
    }
}

Write-ColorOutput "`nDone!" "Green"
