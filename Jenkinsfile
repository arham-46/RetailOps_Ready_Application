pipeline {
    agent {
        label 'zia'
    }

    options {
        timestamps()
    }

    environment {
        IMAGE_NAME = 'retailops'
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
                echo 'Validating Python syntax'
                sh 'python3 -m py_compile app.py'
            }
        }

        stage('Docker Build') {
            steps {
                echo 'Building RetailOps Docker image'
                sh 'docker build -t ${IMAGE_NAME}:${BUILD_NUMBER} .'
            }
        }

        stage('Verify Docker Image') {
            steps {
                sh 'docker image inspect ${IMAGE_NAME}:${BUILD_NUMBER}'
                echo 'Docker image built successfully'
            }
        }
    }

    post {
        success {
            echo 'RetailOps CI pipeline completed successfully!'
        }
        failure {
            echo 'RetailOps CI pipeline failed. Check the stage logs.'
        }
    }
}
