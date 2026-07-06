from flask import Flask, render_template, request, jsonify, redirect, url_for, flash
from flask_cors import CORS
import os
import json
import logging
from datetime import datetime

from config import Config
from sharepoint_client import SharePointClient
from ref_generator import ReferenceGenerator
from document_processor import DocumentProcessor
from intake_manager import IntakeManager

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Initialize Flask app
app = Flask(__name__)
app.secret_key = Config.SECRET_KEY
CORS(app)

# Initialize components
try:
    sharepoint_client = SharePointClient()
    ref_generator = ReferenceGenerator()
    doc_processor = DocumentProcessor()
    intake_manager = IntakeManager()
    logger.info("All components initialized successfully")
except Exception as e:
    logger.error(f"Failed to initialize components: {e}")
    print(f"ERROR: {e}")
    print("Please check your .env file and SharePoint credentials")

# Configuration
UPLOAD_FOLDER = '/tmp'
ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg', 'tiff', 'heic', 'docx', 'doc'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

@app.route('/')
def index():
    """Home page - DOCA Dashboard"""
    return render_template('index.html')

@app.route('/generate-ref', methods=['GET', 'POST'])
def generate_ref():
    """Phase 1: Generate reference number"""
    if request.method == 'POST':
        try:
            metadata = {
                'Title': request.form.get('title', ''),
                'Department': request.form.get('department', '')
            }
            
            result = ref_generator.generate_reference(metadata)
            
            flash(f'Reference number generated: {result["ref_number"]}', 'success')
            return render_template('generate_ref.html', 
                                 ref_number=result['ref_number'],
                                 sequence=result['sequence'])
        except Exception as e:
            flash(f'Error: {str(e)}', 'danger')
    
    return render_template('generate_ref.html', ref_number=None)

@app.route('/upload-document', methods=['GET', 'POST'])
def upload_document():
    """Phase 2 & 3: Upload and process document"""
    if request.method == 'POST':
        try:
            if 'file' not in request.files:
                flash('No file selected', 'danger')
                return redirect(request.url)
            
            file = request.files['file']
            
            if file.filename == '':
                flash('No file selected', 'danger')
                return redirect(request.url)
            
            if not allowed_file(file.filename):
                flash('File type not supported', 'danger')
                return redirect(request.url)
            
            # Prepare metadata
            metadata = {
                'Title': request.form.get('title', file.filename),
                'ClientName': request.form.get('client_name', ''),
                'DocumentType': request.form.get('document_type', ''),
                'Department': request.form.get('department', '')
            }
            
            # Process document
            file_content = file.read()
            result = doc_processor.process_uploaded_document(
                file.filename,
                file_content,
                metadata
            )
            
            # Create intake record
            intake_data = {
                'client_name': metadata['ClientName'],
                'document_type': metadata['DocumentType'],
                'file_link': f"Ref: {result['ref_number']}",
                'comments': f"Uploaded via DOCA system"
            }
            
            intake_manager.create_intake_record(intake_data, result)
            
            flash(f'Document uploaded successfully! Reference: {result["ref_number"]}', 'success')
            return render_template('upload.html', result=result)
            
        except Exception as e:
            flash(f'Error uploading document: {str(e)}', 'danger')
            logger.error(f'Upload error: {e}')
            return redirect(request.url)
    
    return render_template('upload.html', result=None)

@app.route('/search', methods=['GET', 'POST'])
def search():
    """Phase 4: Search for documents"""
    results = []
    search_query = ''
    
    if request.method == 'POST':
        search_query = request.form.get('ref_number', '').strip()
        
        if search_query:
            try:
                # Also check intake list
                intake_result = intake_manager.search_by_reference(search_query)
                if intake_result:
                    results.append({
                        'type': 'intake_record',
                        'data': intake_result
                    })
                
                if not results:
                    flash('No documents found', 'info')
                    
            except Exception as e:
                flash(f'Search error: {str(e)}', 'danger')
                logger.error(f'Search error: {e}')
    
    return render_template('search.html', results=results, query=search_query)

@app.route('/api/generate', methods=['POST'])
def api_generate_ref():
    """API endpoint for reference generation"""
    try:
        data = request.get_json() or {}
        result = ref_generator.generate_reference(data)
        return jsonify({'success': True, 'data': result})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/upload', methods=['POST'])
def api_upload_document():
    """API endpoint for document upload"""
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No file provided'}), 400
        
        file = request.files['file']
        if not allowed_file(file.filename):
            return jsonify({'success': False, 'error': 'File type not supported'}), 400
        
        metadata = {
            'Title': request.form.get('title', file.filename),
            'ClientName': request.form.get('client_name', ''),
            'DocumentType': request.form.get('document_type', ''),
            'Department': request.form.get('department', '')
        }
        
        result = doc_processor.process_uploaded_document(
            file.filename,
            file.read(),
            metadata
        )
        
        return jsonify({'success': True, 'data': result})
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.route('/api/search/<ref_number>', methods=['GET'])
def api_search(ref_number):
    """API endpoint for document search"""
    try:
        result = intake_manager.search_by_reference(ref_number)
        if result:
            return jsonify({'success': True, 'data': result})
        else:
            return jsonify({'success': False, 'error': 'Document not found'}), 404
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500

@app.errorhandler(404)
def not_found(error):
    return render_template('error.html', 
                          error_code=404, 
                          message='Page not found'), 404

@app.errorhandler(500)
def internal_error(error):
    return render_template('error.html',
                          error_code=500,
                          message='Internal server error'), 500

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=Config.DEBUG)