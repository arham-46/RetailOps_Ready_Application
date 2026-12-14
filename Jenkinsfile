
pipeline {
    agent {
        label 'zia'
    }

    options {
        timestamps()
    }

    environment {
        IMAGE_NAME = 'retailops'
        DEPLOY_DIR = '/home/ubuntu/projects/retailops-platform'
    }

    stages {
        stage('Checkout') {
            steps {
                echo 'Checking out RetailOps source code'
                checkout scm
            }
        }

        stage('Validate Python') {
            steps {
                sh 'python3 -m py_compile app.py'
            }
        }

        stage('Docker Build') {
            steps {
                echo 'Building versioned Docker image'
                sh 'docker build -t ${IMAGE_NAME}:${BUILD_NUMBER} .'
            }
        }

        stage('Verify Docker Image') {
            steps {
                sh 'docker image inspect ${IMAGE_NAME}:${BUILD_NUMBER}'
            }
        }

        stage('Deploy to EC2') {
            steps {
                echo 'Deploying RetailOps application'
                sh '''
                    cd ${DEPLOY_DIR}
                    IMAGE_TAG=${BUILD_NUMBER} docker compose up -d --no-deps app
                '''
            }
        }

        stage('Health Check') {
            steps {
                echo 'Checking deployed application health'
                sh '''
                    for i in $(seq 1 15); do
                        if curl -fsS http://127.0.0.1:5000/health; then
                            echo "RetailOps deployment successful!"
                            exit 0
                        fi
                        sleep 3
                    done

                    echo "Application health check failed"
                    exit 1
                '''
            }
        }
    }

    post {
        success {
            echo 'RetailOps CI/CD pipeline completed successfully!'
        }
        failure {
            echo 'RetailOps pipeline failed. Check the stage logs.'
        }
    }
}

